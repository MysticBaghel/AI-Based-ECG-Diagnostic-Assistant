"""Model-specific signal preparation.

Every model in ``ml/registry.json`` carries its own sampling frequency, filter,
normalization and window length. This module applies those facts; it never
assumes that one model's preprocessing is valid for another.

All functions are pure and operate on 1-D ``numpy`` arrays in millivolts, so they
are unit-testable without TensorFlow.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from math import gcd
from typing import Any, Iterable

import numpy as np
from scipy.signal import butter, resample_poly, sosfiltfilt

#: A window must have this many samples before a zero-phase filter is safe.
MIN_FILTER_SAMPLES = 32


class PreprocessError(ValueError):
    """The recording cannot be prepared for a model."""


# --- basic conversions ----------------------------------------------------


def to_array(samples: Iterable[float]) -> np.ndarray:
    array = np.asarray(list(samples), dtype=np.float64)
    if array.ndim != 1:
        array = array.reshape(-1)
    return np.nan_to_num(array, nan=0.0, posinf=0.0, neginf=0.0)


def resample(x: np.ndarray, fs_in: int, fs_out: int) -> np.ndarray:
    """Polyphase resampling to ``fs_out``; a no-op when the rates match."""

    if fs_in <= 0 or fs_out <= 0:
        raise PreprocessError("Sampling frequencies must be positive.")
    array = np.asarray(x, dtype=np.float64).reshape(-1)
    if int(fs_in) == int(fs_out) or array.size == 0:
        return array

    divisor = gcd(int(fs_in), int(fs_out))
    up = int(fs_out) // divisor
    down = int(fs_in) // divisor
    return np.asarray(resample_poly(array, up, down), dtype=np.float64)


def bandpass(
    x: np.ndarray,
    fs: int,
    low_hz: float,
    high_hz: float,
    order: int = 4,
) -> np.ndarray:
    """Zero-phase Butterworth band-pass, as used during training."""

    array = np.asarray(x, dtype=np.float64).reshape(-1)
    nyquist = fs / 2.0
    high = min(float(high_hz), nyquist * 0.95)
    low = max(float(low_hz), 0.01)
    if low >= high or array.size < MIN_FILTER_SAMPLES:
        return array
    sos = butter(int(order), [low, high], btype="band", fs=fs, output="sos")
    try:
        return np.asarray(sosfiltfilt(sos, array), dtype=np.float64)
    except ValueError:
        # A very short tail can trip padlen; leave it unfiltered rather than
        # inventing samples.
        return array


def median_mad(
    x: np.ndarray,
    *,
    scale: float = 1.4826,
    epsilon: float = 1e-6,
    clip: tuple[float, float] | list[float] | None = None,
) -> np.ndarray:
    """Robust per-array normalization: (x - median) / (scale * MAD + eps)."""

    array = np.asarray(x, dtype=np.float64)
    if array.size == 0:
        return array
    median = float(np.median(array))
    mad = float(np.median(np.abs(array - median)))
    normalized = (array - median) / (scale * mad + epsilon)
    if clip is not None:
        normalized = np.clip(normalized, float(clip[0]), float(clip[1]))
    return normalized


def normalize(x: np.ndarray, normalization: dict[str, Any]) -> np.ndarray:
    """Apply the normalization block from the registry."""

    method = str(normalization.get("method") or "").lower()
    if method in {"median_mad", "medianmad"}:
        return median_mad(
            x,
            scale=float(normalization.get("scale") or 1.4826),
            epsilon=float(normalization.get("epsilon") or 1e-6),
            clip=normalization.get("clip"),
        )
    if method in {"global_zscore", "zscore", "z_score"}:
        mean = float(normalization.get("mean") or 0.0)
        std = float(normalization.get("std") or 1.0)
        if std <= 0:
            raise PreprocessError("The registry records a non-positive std.")
        return (np.asarray(x, dtype=np.float64) - mean) / std
    raise PreprocessError(f"Unsupported normalization method {method!r}.")


# --- windows and regions --------------------------------------------------


def iter_windows(
    duration_seconds: float,
    window_seconds: float,
    stride_seconds: float,
    *,
    limit: int | None = None,
) -> list[tuple[float, float]]:
    """Non-padded ``(start, end)`` windows covering a whole recording."""

    if window_seconds <= 0 or stride_seconds <= 0:
        raise PreprocessError("Window and stride must be positive.")
    if duration_seconds < window_seconds:
        return []
    starts: list[float] = []
    cursor = 0.0
    last = duration_seconds - window_seconds
    while cursor <= last + 1e-9:
        starts.append(round(cursor, 6))
        if limit is not None and len(starts) >= limit:
            break
        cursor += stride_seconds
    # Always include the final window so the tail of the recording is analysed.
    if starts and abs(starts[-1] - last) > 1e-6 and (limit is None or len(starts) < limit):
        starts.append(round(last, 6))
    return [(start, round(start + window_seconds, 6)) for start in starts]


def windows_in_regions(
    regions: list[dict[str, float]],
    window_seconds: float,
    stride_seconds: float,
    *,
    limit: int | None = None,
) -> list[tuple[float, float]]:
    """Full windows inside usable regions only; disconnected regions never join."""

    windows: list[tuple[float, float]] = []
    for region in regions:
        start = float(region["start_seconds"])
        end = float(region["end_seconds"])
        if end - start < window_seconds:
            continue
        local: list[tuple[float, float]] = []
        cursor = start
        while cursor + window_seconds <= end + 1e-9:
            local.append((round(cursor, 6), round(cursor + window_seconds, 6)))
            cursor += stride_seconds
        # Include the region's tail window when the stride overshoots it, so a
        # 25 s region with a 30 s window is skipped but a 40 s one is covered.
        tail = round(end - window_seconds, 6)
        if not local or abs(local[-1][0] - tail) > 1e-6:
            local.append((tail, round(tail + window_seconds, 6)))
        windows.extend(local)
        if limit is not None and len(windows) >= limit:
            return windows[:limit]
    return windows


def window_slice(
    x: np.ndarray,
    fs: int,
    start_seconds: float,
    end_seconds: float,
) -> np.ndarray:
    start = max(0, int(round(start_seconds * fs)))
    end = min(len(x), int(round(end_seconds * fs)))
    if end <= start:
        raise PreprocessError("A window fell outside the recording.")
    return x[start:end]


def merge_intervals(
    intervals: list[tuple[float, float]],
    *,
    join_gap_seconds: float = 1e-6,
) -> list[dict[str, float]]:
    """Union of intervals; adjacent ones are merged, real gaps are kept."""

    ordered = sorted(
        (float(start), float(end)) for start, end in intervals if end > start
    )
    merged: list[dict[str, float]] = []
    for start, end in ordered:
        if merged and start <= merged[-1]["end_seconds"] + join_gap_seconds:
            merged[-1]["end_seconds"] = max(merged[-1]["end_seconds"], end)
        else:
            merged.append({"start_seconds": start, "end_seconds": end})
    return [
        {"start_seconds": round(item["start_seconds"], 3), "end_seconds": round(item["end_seconds"], 3)}
        for item in merged
    ]


def complement_intervals(
    intervals: list[dict[str, float]],
    total_seconds: float,
) -> list[dict[str, float]]:
    """Everything inside ``[0, total]`` that the intervals do not cover."""

    covered = merge_intervals(
        [(item["start_seconds"], item["end_seconds"]) for item in intervals]
    )
    missing: list[dict[str, float]] = []
    cursor = 0.0
    for item in covered:
        if item["start_seconds"] > cursor + 1e-6:
            missing.append(
                {"start_seconds": round(cursor, 3), "end_seconds": item["start_seconds"]}
            )
        cursor = max(cursor, item["end_seconds"])
    if total_seconds > cursor + 1e-6:
        missing.append(
            {"start_seconds": round(cursor, 3), "end_seconds": round(total_seconds, 3)}
        )
    return missing


def duration_of(regions: list[dict[str, float]]) -> float:
    return round(
        sum(max(0.0, item["end_seconds"] - item["start_seconds"]) for item in regions), 3
    )


def overlaps(region: dict[str, float], start_seconds: float, end_seconds: float) -> bool:
    return (
        start_seconds < float(region["end_seconds"]) - 1e-9
        and end_seconds > float(region["start_seconds"]) + 1e-9
    )


# --- timestamps -----------------------------------------------------------


def timestamp_at(
    start: datetime | None,
    seconds: float,
) -> str | None:
    """Absolute timestamp for a recording-relative offset, if the start is known."""

    if start is None:
        return None
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    moment = start + timedelta(seconds=float(seconds))
    return moment.astimezone(timezone.utc).isoformat()


def parse_start_time(chunks: list[dict]) -> datetime | None:
    """The first chunk's ``start_time``; the analysis timeline's origin."""

    for chunk in sorted(chunks, key=lambda item: item.get("chunk_index", 0)):
        value = chunk.get("start_time")
        if value is None:
            continue
        if isinstance(value, datetime):
            return value
        if isinstance(value, str):
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                continue
            return parsed
    return None


def sample_rate_of(chunks: list[dict]) -> int | None:
    rates = {
        int(chunk.get("sample_rate_hz") or 0)
        for chunk in chunks
        if chunk.get("sample_rate_hz")
    }
    if len(rates) != 1:
        return None
    return rates.pop()


def rounded(value: float | None, digits: int = 4) -> float | None:
    if value is None or not math.isfinite(float(value)):
        return None
    return round(float(value), digits)


__all__ = [
    "MIN_FILTER_SAMPLES",
    "PreprocessError",
    "bandpass",
    "complement_intervals",
    "duration_of",
    "iter_windows",
    "median_mad",
    "merge_intervals",
    "normalize",
    "overlaps",
    "parse_start_time",
    "resample",
    "rounded",
    "sample_rate_of",
    "timestamp_at",
    "to_array",
    "window_slice",
    "windows_in_regions",
]
