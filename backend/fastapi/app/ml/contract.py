"""DSP-only analysis payloads.

This module has **no** NumPy/SciPy imports, so the API can build a live-preview
or pipeline-disabled response on a deployment where the ML extras are not
installed. It never turns a missing model into a negative finding.
"""

from __future__ import annotations

from typing import Any

from app.ml.evaluation import model_evaluation
from app.ml.registry import ModelRegistry, ModelSpec, RegistryError

BASE_LIMITATIONS = [
    "Single-lead ECG: rhythm and morphology assessment is limited compared with a clinical 12-lead ECG.",
    "Every model is an experimental screening tool. None of these outputs is a diagnosis.",
    "A model that is unavailable or could not run is reported as unavailable, never as a negative finding.",
    "Findings apply only to the signal regions that passed the quality gate.",
    "A qualified clinician must interpret the recording in the clinical context.",
]


def _model_block(
    spec: ModelSpec,
    registry: ModelRegistry,
    *,
    available: bool,
    reason: str,
) -> dict[str, Any]:
    return {
        "id": spec.id,
        "role": spec.role,
        "name": spec.name,
        "version": spec.version,
        "sha256": registry.sha256_of(spec.id),
        "available": available,
        "reason": reason,
        "sampling_rate_hz": spec.sampling_rate_hz,
        "window_seconds": spec.window_seconds,
        "threshold": spec.threshold,
        "thresholds": spec.thresholds,
        "preprocessing_confidence": spec.preprocessing_confidence,
        "architecture": spec.architecture,
        "dataset": spec.dataset,
    }


def _input_source(simulation: dict[str, Any] | None) -> str:
    if not simulation:
        return "device"
    return "csv" if simulation.get("kind") == "csv" else "simulator"


def unavailable_payload(
    *,
    session_id: str,
    base: dict[str, Any],
    simulation: dict[str, Any] | None,
    registry: ModelRegistry,
    reason: str,
    status: str | None = None,
) -> dict[str, Any]:
    """A DSP-only payload whose model sections all say "unavailable"."""

    try:
        model_rows = registry.status()
    except RegistryError:
        model_rows = []

    models_block = [
        _model_block(
            registry.get(row["id"]),
            registry,
            available=bool(row.get("available")),
            reason=str(row.get("reason") or ""),
        )
        for row in model_rows
        if row.get("role") in {"quality", "abnormality", "rhythm", "pvc", "pac"}
    ]
    unavailable = [
        {"role": row["role"], "id": row["id"], "reason": reason} for row in models_block
    ]

    signal_block = dict(base.get("signal") or {})
    quality = dict(signal_block.get("quality") or {})
    duration = float(signal_block.get("duration_seconds") or 0.0)
    # The DSP result predates the v2 quality section: give it the same shape a
    # DSP fallback from the quality gate would have, so the UI never shows
    # "usable, 0 s" or an empty status.
    quality.setdefault("status", quality.get("level") or "unusable")
    quality.setdefault("source", "dsp")
    if quality.get("usable"):
        quality.setdefault("usable_seconds", round(duration, 3))
        quality.setdefault("unusable_seconds", 0.0)
        quality.setdefault("usable_percentage", 100.0)
        quality.setdefault(
            "usable_regions",
            [{"start_seconds": 0.0, "end_seconds": round(duration, 3)}],
        )
    quality["model"] = quality.get("model") or {
        "id": "quality",
        "name": None,
        "version": None,
        "sha256": None,
        "available": False,
        "reason": reason,
    }
    signal_block["quality"] = quality
    measurements = dict(base.get("measurements") or {})
    measurements.setdefault("beats_analyzed", 0)

    usable_seconds = float(quality.get("usable_seconds") or 0.0)
    recording = {
        "input_source": _input_source(simulation),
        "duration_seconds": round(duration, 3),
        "sample_rate_hz": signal_block.get("sample_rate_hz"),
        "sample_count": int(signal_block.get("sample_count") or 0),
        "chunks": int(signal_block.get("chunks") or 0),
        "analyzed_seconds": usable_seconds,
        "usable_seconds": usable_seconds,
        "unusable_seconds": round(max(0.0, duration - usable_seconds), 3),
        "usable_percentage": quality.get("usable_percentage", 0.0),
    }

    return {
        "session_id": session_id,
        "schema_version": registry.schema_version,
        "pipeline_version": registry.pipeline_version,
        "status": status or base.get("status") or "unusable",
        "recording": recording,
        "signal": signal_block,
        "measurements": measurements,
        "abnormality": {
            "status": "unavailable",
            "available": False,
            "reason": reason,
            "classes": {},
            "positive_categories": [],
            "windows": [],
        },
        "rhythm": {
            "status": "unavailable",
            "available": False,
            "reason": reason,
            "afib_detected": None,
            "afib_probability": None,
            "windows": [],
            "regions": [],
        },
        "pvc": {
            "status": "unavailable",
            "available": False,
            "reason": reason,
            "count": None,
            "burden_percent": None,
            "beats": [],
        },
        "pac": {
            "status": "unavailable",
            "available": False,
            "reason": reason,
            "count": None,
            "burden_percent": None,
            "beats": [],
        },
        "beats": {"timeline": [], "ambiguous": [], "analyzed_beats": 0, "detected_beats": 0},
        "models": models_block,
        "unavailable_models": unavailable,
        "findings": [reason],
        "conflicts": [],
        "quality_limitations": [],
        "warnings": [],
        "limitations": BASE_LIMITATIONS,
        "model_evaluation": model_evaluation(),
        "recording_evaluation": {
            "available": False,
            "reason": (
                "Recording-specific evaluation unavailable — ground truth "
                "annotations required."
            ),
            "models": {},
        },
        "simulation": simulation,
    }


__all__ = ["BASE_LIMITATIONS", "unavailable_payload"]
