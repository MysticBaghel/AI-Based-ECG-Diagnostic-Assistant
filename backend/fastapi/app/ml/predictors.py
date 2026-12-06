"""Stages 3 and 5: per-model inference.

One function per model, each using only that model's registry facts. The models
are independent: PTB-XL never influences rhythm and vice versa. Each returns
plain dictionaries so the aggregator stays the only place that applies clinical
policy.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from app.ml import preprocess
from app.ml.registry import ModelSpec
from app.ml.runtime import ModelRuntime

logger = logging.getLogger(__name__)


@dataclass
class WindowPredictions:
    windows: list[dict[str, Any]] = field(default_factory=list)
    truncated: bool = False
    error: str = ""


# --- signal preparation ---------------------------------------------------


def ptbxl_signal(raw: np.ndarray, fs_in: int, spec: ModelSpec) -> np.ndarray:
    """100 Hz + the artifact's global mean/std (no undocumented filter).

    PTB-XL records were stored at 100 Hz, so resampling is the only signal
    preparation the artifact declares before the global Z-score.
    """

    signal = preprocess.resample(raw, fs_in, spec.sampling_rate_hz)
    return preprocess.normalize(signal, spec.normalization)


def rhythm_signal(raw: np.ndarray, fs_in: int, spec: ModelSpec) -> np.ndarray:
    """Filter at the acquisition rate, then resample to 100 Hz.

    This order is the AFib V2 training pipeline:

        raw 250 Hz -> 0.5-40 Hz band-pass at 250 Hz -> 100 Hz -> 30 s window

    Filtering after resampling would move the 40 Hz cut-off relative to the
    original sampling grid and change the signal the model was trained on.
    """

    filtered = _apply_filter(raw, spec, fs_in)
    return preprocess.resample(filtered, fs_in, spec.sampling_rate_hz)


def beat_signal(raw: np.ndarray, fs_in: int, spec: ModelSpec) -> np.ndarray:
    """Resample to 250 Hz, then apply the artifact's 0.5–45 Hz band-pass.

    The beat models were trained on 250 Hz windows, so their filter belongs in
    the model sampling domain. Median/MAD normalization is applied per beat
    afterwards, in :mod:`app.ml.beats`.
    """

    signal = preprocess.resample(raw, fs_in, spec.sampling_rate_hz)
    return _apply_filter(signal, spec, spec.sampling_rate_hz)


def _apply_filter(
    signal: np.ndarray,
    spec: ModelSpec,
    sample_rate_hz: int,
) -> np.ndarray:
    config = spec.filter or {}
    if not config:
        return signal
    return preprocess.bandpass(
        signal,
        sample_rate_hz,
        float(config.get("low_hz", 0.5)),
        float(config.get("high_hz", 40.0)),
        int(config.get("order", 4)),
    )


# --- Model 1: PTB-XL ------------------------------------------------------


def predict_ptbxl(
    spec: ModelSpec,
    runtime: ModelRuntime,
    signal: np.ndarray,
    regions: list[dict[str, float]],
    *,
    max_windows: int,
) -> WindowPredictions:
    """Multi-label probabilities for every 10 s window inside usable regions."""

    pairs = preprocess.windows_in_regions(
        regions,
        spec.window_seconds,
        spec.stride_seconds,
        limit=max_windows + 1,
    )
    truncated = len(pairs) > max_windows
    pairs = pairs[:max_windows]
    if not pairs:
        return WindowPredictions([], False, "")

    try:
        batch = np.stack(
            [
                preprocess.window_slice(
                    signal,
                    spec.sampling_rate_hz,
                    start,
                    end,
                )[..., None]
                for start, end in pairs
            ]
        ).astype("float32")
        probabilities = runtime.predict_batches(spec.id, batch)
    except Exception as exc:  # noqa: BLE001 - the caller turns this into unavailable
        logger.warning("PTB-XL inference failed: %s", exc)
        return WindowPredictions([], truncated, str(exc)[:300])

    rows: list[dict[str, Any]] = []
    for (start, end), row in zip(pairs, probabilities):
        values = [round(float(value), 4) for value in np.asarray(row).reshape(-1)]
        by_class = dict(zip(spec.classes, values))
        positive = [
            name
            for name in spec.classes
            if by_class.get(name, 0.0) >= float(spec.thresholds[name])
        ]
        rows.append(
            {
                "start_seconds": round(start, 3),
                "end_seconds": round(end, 3),
                "probabilities": by_class,
                "positive_categories": positive,
            }
        )
    return WindowPredictions(rows, truncated, "")


# --- Model 2: rhythm ------------------------------------------------------


def predict_rhythm(
    spec: ModelSpec,
    runtime: ModelRuntime,
    signal: np.ndarray,
    regions: list[dict[str, float]],
    *,
    max_windows: int,
) -> WindowPredictions:
    """AFib probability for every 30 s window inside usable regions."""

    pairs = preprocess.windows_in_regions(
        regions,
        spec.window_seconds,
        spec.stride_seconds,
        limit=max_windows + 1,
    )
    truncated = len(pairs) > max_windows
    pairs = pairs[:max_windows]
    if not pairs:
        return WindowPredictions([], False, "")

    try:
        batch = np.stack(
            [
                preprocess.normalize(
                    preprocess.window_slice(
                        signal, spec.sampling_rate_hz, start, end
                    ),
                    spec.normalization,
                )[..., None]
                for start, end in pairs
            ]
        ).astype("float32")
        probabilities = runtime.predict_batches(spec.id, batch)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Rhythm inference failed: %s", exc)
        return WindowPredictions([], truncated, str(exc)[:300])

    threshold = spec.decision_threshold
    rows: list[dict[str, Any]] = []
    for (start, end), value in zip(pairs, probabilities):
        probability = float(np.asarray(value).reshape(-1)[0])
        rows.append(
            {
                "start_seconds": round(start, 3),
                "end_seconds": round(end, 3),
                "afib_probability": round(probability, 4),
                "positive": bool(probability >= threshold),
                "threshold": threshold,
            }
        )
    return WindowPredictions(rows, truncated, "")


# --- Models 3 and 4: PVC / PAC -------------------------------------------


def predict_beats(
    spec: ModelSpec,
    runtime: ModelRuntime,
    windows: np.ndarray,
    features: np.ndarray,
) -> list[float]:
    """One probability per eligible beat, in beat order."""

    if windows.shape[0] == 0:
        return []
    try:
        output = runtime.predict_batches(spec.id, [windows, features])
    except Exception as exc:  # noqa: BLE001
        logger.warning("%s inference failed: %s", spec.name, exc)
        raise RuntimeError(str(exc)[:300]) from exc
    return [float(value) for value in np.asarray(output).reshape(-1)]


__all__ = [
    "WindowPredictions",
    "beat_signal",
    "predict_beats",
    "predict_ptbxl",
    "predict_rhythm",
    "ptbxl_signal",
    "rhythm_signal",
]
