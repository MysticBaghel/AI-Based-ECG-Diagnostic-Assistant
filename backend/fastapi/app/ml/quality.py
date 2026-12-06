"""Stage 2: the signal-quality gate (Model 5).

The model answers one question per 10 s window: is this segment clean enough for
the cardiac models? Its output is a *noise* score, so ``quality = 1 - noise`` and
a window is usable when ``noise < spec.threshold`` (the decision threshold in
``ml/registry.json``; it is never hardcoded here).

The mask this module produces is the single source of truth for every downstream
model: they only receive windows and beats fully inside a usable region, and
disconnected regions are never joined.

Model 5 does not see every artifact type equally well (a synthetic motion-spike
test scored 0.00), so the deterministic DSP quality result is kept as a second,
fatal-only gate. Neither gate is allowed to turn an unusable recording into a
"normal" one.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import numpy as np

from app.ml import preprocess
from app.ml.registry import ModelSpec
from app.ml.runtime import ModelRuntime

logger = logging.getLogger(__name__)


@dataclass
class QualityGate:
    """Everything downstream needs to know about signal usability."""

    section: dict[str, Any]
    usable_regions: list[dict[str, float]] = field(default_factory=list)
    excluded_regions: list[dict[str, float]] = field(default_factory=list)
    windows: list[dict[str, Any]] = field(default_factory=list)
    usable_seconds: float = 0.0
    usable: bool = False
    score: float = 0.0
    level: str = "unusable"
    reasons: list[str] = field(default_factory=list)
    model_available: bool = False
    model_reason: str = ""
    gate_applied: bool = True
    assessed: bool = True


def _model_block(spec: ModelSpec, available: bool, reason: str) -> dict[str, Any]:
    return {
        "id": spec.id,
        "name": spec.name,
        "version": spec.version,
        "sha256": None,
        "available": available,
        "reason": reason,
        "threshold": spec.threshold,
        "window_seconds": spec.window_seconds,
        "sampling_rate_hz": spec.sampling_rate_hz,
        "preprocessing_confidence": spec.preprocessing_confidence,
    }


def _fallback_reasons(
    dsp_quality: dict[str, Any],
    model_reason: str,
) -> list[str]:
    reasons = list(dsp_quality.get("reasons") or [])
    if model_reason:
        reasons.append(model_reason)
    return reasons


def assess_quality(
    raw: np.ndarray,
    sample_rate_hz: int,
    *,
    dsp_quality: dict[str, Any],
    spec: ModelSpec,
    runtime: ModelRuntime,
    min_usable_seconds: float,
    start_time: datetime | None = None,
    enforce: bool = True,
) -> QualityGate:
    """Evaluate Model 5 and build the usable/excluded time regions.

    ``enforce=False`` is the experimental research mode: Model 5 is **not run**,
    the whole recording is analysed, and the section reports ``assessed: false``
    with ``status: not_assessed``. Clinical screening always uses
    ``enforce=True``.
    """

    duration = len(raw) / sample_rate_hz if sample_rate_hz else 0.0

    if not enforce:
        # The research toggle disables quality assessment itself, not merely
        # its enforcement. Do not run Model 5 and do not reuse another run's
        # quality windows or regions.
        region = {
            "start_seconds": 0.0,
            "end_seconds": round(duration, 3),
            **_timestamps(start_time, 0.0, duration),
        }
        reason = (
            "Signal quality assessment was disabled for this experimental analysis; "
            "the complete recording was analysed."
        )
        section = {
            "status": "not_assessed",
            "usable": True,
            "score": None,
            "level": "not_assessed",
            "reasons": [reason],
            "usable_seconds": round(duration, 3),
            "unusable_seconds": 0.0,
            "usable_percentage": 100.0 if duration > 0 else 0.0,
            "diagnostic_usable_seconds": None,
            "diagnostic_usable_percentage": None,
            "usable_regions": [region] if duration > 0 else [],
            "excluded_regions": [],
            "diagnostic_excluded_regions": [],
            "windows": [],
            "model": _model_block(
                spec,
                True,
                "Signal quality assessment was disabled for this experimental run.",
            ),
            "source": "disabled",
            "gate_applied": False,
            "assessed": False,
        }
        return QualityGate(
            section=section,
            usable_regions=section["usable_regions"],
            excluded_regions=[],
            windows=[],
            usable_seconds=section["usable_seconds"],
            usable=True,
            score=0.0,
            level="not_assessed",
            reasons=[reason],
            model_available=True,
            model_reason="",
            gate_applied=False,
            assessed=False,
        )

    dsp_usable = bool(dsp_quality.get("usable"))
    fatal = bool(dsp_quality.get("flatline")) or bool(dsp_quality.get("clipping"))

    available, reason = runtime.available(spec.id)
    model = _model_block(spec, available, reason)

    if not available:
        return _without_model(
            raw=raw,
            duration=duration,
            dsp_quality=dsp_quality,
            model=model,
            min_usable_seconds=min_usable_seconds,
            start_time=start_time,
            reason=reason or "The signal-quality model is unavailable.",
        )

    if duration < spec.window_seconds:
        return _without_model(
            raw=raw,
            duration=duration,
            dsp_quality=dsp_quality,
            model=model,
            min_usable_seconds=min_usable_seconds,
            start_time=start_time,
            reason=(
                f"The recording is {duration:.1f} s, shorter than the "
                f"{spec.window_seconds:g} s quality window; the deterministic "
                "quality score was used instead."
            ),
        )

    try:
        prepared = preprocess.resample(raw, sample_rate_hz, spec.sampling_rate_hz)
        windows = preprocess.iter_windows(
            len(prepared) / spec.sampling_rate_hz,
            spec.window_seconds,
            spec.stride_seconds,
        )
        if not windows:
            raise preprocess.PreprocessError("No complete quality window was available.")

        batch = np.stack(
            [
                preprocess.normalize(
                    preprocess.window_slice(prepared, spec.sampling_rate_hz, start, end),
                    spec.normalization,
                )[..., None]
                for start, end in windows
            ]
        ).astype("float32")
        noise_scores = runtime.predict_batches(spec.id, batch).reshape(-1).astype(float)
    except Exception as exc:  # noqa: BLE001 - fall back, never invent a mask
        logger.warning("Quality assessment failed: %s", exc)
        return _without_model(
            raw=raw,
            duration=duration,
            dsp_quality=dsp_quality,
            model=model,
            min_usable_seconds=min_usable_seconds,
            start_time=start_time,
            reason=f"The signal-quality model could not score this recording: {str(exc)[:200]}",
        )

    threshold = spec.decision_threshold
    rows: list[dict[str, Any]] = []
    clean_intervals: list[tuple[float, float]] = []
    for (start, end), noise in zip(windows, noise_scores):
        clean = bool(noise < threshold)
        rows.append(
            {
                "start_seconds": round(start, 3),
                "end_seconds": round(end, 3),
                "timestamp_start": preprocess.timestamp_at(start_time, start),
                "timestamp_end": preprocess.timestamp_at(start_time, end),
                "noise_probability": round(float(noise), 4),
                "noise_score": round(float(noise), 4),
                "quality_score": round(1.0 - float(noise), 4),
                "clean": clean,
            }
        )
        if clean:
            clean_intervals.append((start, end))

    usable_regions = _stamp_regions(
        preprocess.merge_intervals(clean_intervals), start_time
    )
    excluded_regions = _stamp_regions(
        preprocess.complement_intervals(usable_regions, duration), start_time
    )
    for region in excluded_regions:
        region["reason"] = _exclusion_reason(region, rows, threshold)

    usable_seconds = preprocess.duration_of(usable_regions)

    if fatal or not dsp_usable:
        # DSP found something the model did not (or flagged the trace as
        # unusable): withhold the whole recording rather than trust a clean
        # window verdict.
        usable_regions = []
        excluded_regions = [
            {
                "start_seconds": 0.0,
                "end_seconds": round(duration, 3),
                **_timestamps(start_time, 0.0, duration),
                "reason": "The deterministic signal checks failed.",
            }
        ]
        usable_seconds = 0.0
        reasons = list(dsp_quality.get("reasons") or [])
    else:
        reasons = _mask_reasons(rows, usable_regions, usable_seconds, threshold)

    usable = usable_seconds >= min_usable_seconds and not fatal
    ratio = (usable_seconds / duration * 100.0) if duration else 0.0
    level = _level(ratio, usable_seconds, min_usable_seconds, usable)
    mean_quality = (
        float(np.mean([1.0 - row["noise_score"] for row in rows])) if rows else 0.0
    )

    section = {
        "status": level,
        "usable": usable,
        "score": round(mean_quality * 100.0, 1),
        "level": level,
        "reasons": reasons,
        "usable_seconds": usable_seconds,
        "unusable_seconds": round(max(0.0, duration - usable_seconds), 3),
        "usable_percentage": round(ratio, 1),
        "diagnostic_usable_seconds": round(usable_seconds, 3),
        "diagnostic_usable_percentage": round(ratio, 1),
        "usable_regions": usable_regions,
        "excluded_regions": excluded_regions,
        "diagnostic_excluded_regions": list(excluded_regions),
        "windows": rows,
        "model": model,
        "source": "model",
        "gate_applied": True,
        "assessed": True,
    }
    return QualityGate(
        section=section,
        usable_regions=usable_regions,
        excluded_regions=excluded_regions,
        windows=rows,
        usable_seconds=usable_seconds,
        usable=usable,
        score=float(section["score"]),
        level=level,
        reasons=reasons,
        model_available=True,
        model_reason="",
        gate_applied=True,
        assessed=True,
    )


def _without_model(
    *,
    raw: np.ndarray,
    duration: float,
    dsp_quality: dict[str, Any],
    model: dict[str, Any],
    min_usable_seconds: float,
    start_time: datetime | None,
    reason: str,
) -> QualityGate:
    """Use the deterministic score when Model 5 cannot run.

    This is a documented fallback, not a silent substitution: the section says
    ``source: dsp`` and carries the model's ``available: false`` plus the reason.
    """

    usable = bool(dsp_quality.get("usable")) and duration >= min_usable_seconds
    fatal = bool(dsp_quality.get("flatline")) or bool(dsp_quality.get("clipping"))
    usable = usable and not fatal
    regions = (
        [
            {
                "start_seconds": 0.0,
                "end_seconds": round(duration, 3),
                **_timestamps(start_time, 0.0, duration),
            }
        ]
        if usable
        else []
    )
    excluded = (
        []
        if usable
        else [
            {
                "start_seconds": 0.0,
                "end_seconds": round(duration, 3),
                **_timestamps(start_time, 0.0, duration),
                "reason": reason,
            }
        ]
    )
    usable_seconds = preprocess.duration_of(regions)
    reasons = _fallback_reasons(dsp_quality, reason)
    level = str(dsp_quality.get("level") or "unusable") if usable else "unusable"

    section = {
        "status": level,
        "usable": usable,
        "score": dsp_quality.get("score"),
        "level": level,
        "reasons": reasons,
        "usable_seconds": usable_seconds,
        "unusable_seconds": round(max(0.0, duration - usable_seconds), 3),
        "usable_percentage": round((usable_seconds / duration * 100.0) if duration else 0.0, 1),
        "usable_regions": regions,
        "excluded_regions": excluded,
        "windows": [],
        "model": model,
        "source": "dsp",
        "gate_applied": True,
        "assessed": True,
    }
    return QualityGate(
        section=section,
        usable_regions=regions,
        excluded_regions=excluded,
        windows=[],
        usable_seconds=usable_seconds,
        usable=usable,
        score=float(dsp_quality.get("score") or 0.0),
        level=level,
        reasons=reasons,
        model_available=False,
        model_reason=reason,
        gate_applied=True,
        assessed=True,
    )


def _timestamps(
    start_time: datetime | None,
    start_seconds: float,
    end_seconds: float,
) -> dict[str, str]:
    """Absolute UTC bounds for a region, omitted when the origin is unknown."""

    if start_time is None:
        return {}
    return {
        "timestamp_start": preprocess.timestamp_at(start_time, start_seconds) or "",
        "timestamp_end": preprocess.timestamp_at(start_time, end_seconds) or "",
    }


def _stamp_regions(
    regions: list[dict[str, float]],
    start_time: datetime | None,
) -> list[dict[str, float]]:
    for region in regions:
        region.update(_timestamps(start_time, region["start_seconds"], region["end_seconds"]))
    return regions


def _exclusion_reason(
    region: dict[str, float],
    windows: list[dict[str, Any]],
    threshold: float,
) -> str:
    overlapping = [
        row
        for row in windows
        if preprocess.overlaps(region, row["start_seconds"], row["end_seconds"])
    ]
    noisy = [row for row in overlapping if not row["clean"]]
    if noisy:
        worst = max(noisy, key=lambda row: row["noise_score"])
        return (
            f"noise score {worst['noise_score']:.3f} ≥ {threshold:.4f} "
            f"(window {worst['start_seconds']:.0f}–{worst['end_seconds']:.0f} s)"
        )
    return "outside a complete quality window"


def _mask_reasons(
    rows: list[dict[str, Any]],
    regions: list[dict[str, float]],
    usable_seconds: float,
    threshold: float,
) -> list[str]:
    reasons: list[str] = []
    noisy = [row for row in rows if not row["clean"]]
    if noisy:
        reasons.append(
            f"The quality model classified {len(noisy)} of {len(rows)} quality "
            f"windows as noisy (noise score ≥ {threshold:.4f})."
        )
    if usable_seconds <= 0:
        reasons.append("No contiguous clean region was long enough for analysis.")
    elif len(regions) > 1:
        reasons.append(
            f"The clean signal is split across {len(regions)} separate regions; "
            "they are analysed independently and never joined."
        )
    if not reasons:
        reasons.append("All quality windows are clean.")
    return reasons


def _level(ratio: float, usable_seconds: float, minimum: float, usable: bool) -> str:
    if not usable or usable_seconds < minimum:
        return "unusable"
    if ratio >= 90.0:
        return "good"
    if ratio >= 50.0:
        return "fair"
    return "poor"


__all__ = ["QualityGate", "assess_quality"]
