"""Gated vs ungated comparison for a simulation/research recording.

The comparison is built from two stored analysis payloads (the same production
pipeline, run in two modes), never from a second inference implementation. It is
attached to the newer analysis so the UI and PDF can show both modes side by
side and, when annotations exist, both recording-specific matrices.
"""

from __future__ import annotations

from typing import Any

from app.ml.recording_eval import Annotation, AnnotationError, evaluate_recording, parse_annotations
from app.ml.preprocess import duration_of

MODES = ("clinical", "research_ungated")


def analysis_mode(payload: dict[str, Any]) -> str:
    """The mode of a stored payload; old analyses had clinical gating only."""

    mode = str(payload.get("analysis_mode") or "clinical")
    return mode if mode in MODES else "clinical"


def _quality_summary(payload: dict[str, Any]) -> dict[str, Any]:
    quality = ((payload.get("signal") or {}).get("quality") or {})
    windows = quality.get("windows") or []
    noisy = [row for row in windows if isinstance(row, dict) and not row.get("clean")]
    diagnostic = quality.get("diagnostic_excluded_regions") or []
    excluded = quality.get("excluded_regions") or []
    return {
        "gate_applied": bool(quality.get("gate_applied", True)),
        "assessed": (
            quality.get("assessed") is not False
            and not (
                quality.get("assessed") is None
                and payload.get("analysis_mode") == "research_ungated"
            )
        ),
        "status": quality.get("status") or quality.get("level"),
        "usable_seconds": quality.get("usable_seconds"),
        "unusable_seconds": quality.get("unusable_seconds"),
        "usable_percentage": quality.get("usable_percentage"),
        "diagnostic_usable_percentage": quality.get("diagnostic_usable_percentage"),
        "diagnostic_noisy_seconds": round(duration_of(diagnostic), 3),
        "excluded_seconds": round(duration_of(excluded), 3),
        "quality_windows": len(windows),
        "noisy_windows": len(noisy),
    }


def _prediction_summary(payload: dict[str, Any]) -> dict[str, Any]:
    abnormality = payload.get("abnormality") or {}
    rhythm = payload.get("rhythm") or {}
    pvc = payload.get("pvc") or {}
    pac = payload.get("pac") or {}
    return {
        "status": payload.get("status"),
        "rhythm_status": rhythm.get("status"),
        "afib_detected": rhythm.get("afib_detected"),
        "afib_probability": rhythm.get("afib_probability"),
        "flagged_percentage_of_analyzed": rhythm.get("flagged_percentage_of_analyzed"),
        "coverage_limited": bool(rhythm.get("coverage_limited")),
        "coverage_reason": rhythm.get("coverage_reason"),
        "abnormality_status": abnormality.get("status"),
        "positive_categories": list(abnormality.get("positive_categories") or []),
        "normal_pattern": abnormality.get("normal_pattern"),
        "pvc_status": pvc.get("status"),
        "pvc_count": pvc.get("count"),
        "pvc_burden": pvc.get("burden_percent"),
        "pvc_analyzed": pvc.get("analyzed_beats"),
        "pac_status": pac.get("status"),
        "pac_count": pac.get("count"),
        "pac_burden": pac.get("burden_percent"),
        "pac_analyzed": pac.get("analyzed_beats"),
    }


def _recording_evaluation(
    payload: dict[str, Any],
    annotations: list[Annotation] | None,
    kind: str | None,
    parse_error: str | None,
) -> dict[str, Any]:
    existing = payload.get("recording_evaluation") or {}
    if annotations is not None and kind is not None:
        return evaluate_recording(payload, annotations, kind)
    if existing.get("available"):
        return existing
    return {
        "available": False,
        "reason": parse_error
        or existing.get("reason")
        or "Recording-specific evaluation unavailable — ground truth annotations required.",
        "models": {},
    }


def _parse(annotation_text: str | None) -> tuple[list[Annotation] | None, str | None, str | None]:
    if not annotation_text:
        return None, None, None
    try:
        annotations, kind = parse_annotations(annotation_text)
        return annotations, kind, None
    except AnnotationError as exc:
        return None, None, str(exc)
    except Exception as exc:  # noqa: BLE001 - comparison must not fail analysis
        return None, None, f"The annotation file could not be evaluated: {str(exc)[:200]}"


def build_comparison(
    *,
    current: dict[str, Any],
    previous: dict[str, Any] | None,
    annotation_text: str | None = None,
) -> dict[str, Any]:
    """Compare the current analysis with a previous one of the other mode."""

    current_mode = analysis_mode(current)
    if previous is None:
        return {
            "available": False,
            "current_mode": current_mode,
            "reason": (
                "Run the other analysis mode once to compare gated and ungated "
                "predictions for this recording."
            ),
        }

    previous_mode = analysis_mode(previous)
    if previous_mode == current_mode:
        return {
            "available": False,
            "current_mode": current_mode,
            "reason": "The stored comparison run used the same quality-gate mode.",
        }

    annotations, kind, parse_error = _parse(annotation_text)
    return {
        "available": True,
        "current_mode": current_mode,
        "previous_mode": previous_mode,
        "previous_analysis_version": previous.get("analysis_version"),
        "quality": {
            current_mode: _quality_summary(current),
            previous_mode: _quality_summary(previous),
        },
        "predictions": {
            current_mode: _prediction_summary(current),
            previous_mode: _prediction_summary(previous),
        },
        "recording_evaluation": {
            current_mode: _recording_evaluation(current, annotations, kind, parse_error),
            previous_mode: _recording_evaluation(previous, annotations, kind, parse_error),
        },
        "notes": [
            "Clinical mode runs the signal-quality model and applies the quality "
            "gate. The experimental mode does not run the quality model and "
            "analyses the complete recording.",
            "Both modes use the same four screening models and thresholds.",
        ],
    }


__all__ = ["analysis_mode", "build_comparison"]
