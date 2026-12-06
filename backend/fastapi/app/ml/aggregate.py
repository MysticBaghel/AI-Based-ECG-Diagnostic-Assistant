"""Stage 6: the deterministic aggregator.

This is application logic, not a sixth model. It owns every clinical *policy*
decision: what counts as a finding, how windows become regions, how burdens are
computed, what happens when two beat models disagree, and when the honest answer
is "insufficient data" or "model unavailable".

The rules implement section 9 of the brief (Cases 1–8) and are covered by
``tests/test_ml_aggregate.py``.
"""

from __future__ import annotations

import logging
import math
from datetime import datetime
from typing import Any

import numpy as np

from app.ml import beats as beat_module
from app.ml import predictors, preprocess
from app.ml.evaluation import model_evaluation
from app.ml.quality import QualityGate, assess_quality
from app.ml.registry import ModelRegistry, ModelSpec
from app.ml.runtime import ModelRuntime

logger = logging.getLogger(__name__)

#: A negative rhythm result on a recording with a large excluded portion is a
#: limited assessment, not a confirmed negative. This is analysis policy, not a
#: model threshold.
MIN_RHYTHM_COVERAGE_PERCENT = 80.0

ALL_NEGATIVE_SENTENCE = (
    "No abnormalities detected by the available models in the analyzed ECG "
    "segments."
)

BASE_LIMITATIONS = [
    "Single-lead ECG: rhythm and morphology assessment is limited compared with a clinical 12-lead ECG.",
    "Every model is an experimental screening tool. None of these outputs is a diagnosis.",
    "A model that is unavailable or could not run is reported as unavailable, never as a negative finding.",
    "Findings apply only to the signal regions that passed the quality gate.",
    "A qualified clinician must interpret the recording in the clinical context.",
]


# --- helpers --------------------------------------------------------------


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


def _unavailable_section(spec: ModelSpec, reason: str) -> dict[str, Any]:
    return {
        "status": "unavailable",
        "available": False,
        "reason": reason,
        "model": {
            "id": spec.id,
            "name": spec.name,
            "version": spec.version,
            "sha256": None,
            "available": False,
            "reason": reason,
        },
    }


def _heart_rate_stats(rr_intervals_ms: list[float]) -> tuple[float | None, float | None]:
    rates = [60000.0 / value for value in rr_intervals_ms if value and value > 0]
    if not rates:
        return None, None
    return round(min(rates), 1), round(max(rates), 1)


def _mean(values: list[float]) -> float | None:
    return round(float(np.mean(values)), 4) if values else None


def _truncation_warning(label: str, limit: int) -> str:
    return (
        f"The recording has more {label} than the configured cap of {limit}; "
        "only the first windows/beats were scored. Increase the cap to analyse "
        "all of it."
    )


# --- main entry point -----------------------------------------------------


def aggregate(
    *,
    session_id: str,
    base: dict[str, Any],
    chunks: list[dict[str, Any]],
    raw: np.ndarray | None,
    sample_rate_hz: int | None,
    simulation: dict[str, Any] | None,
    registry: ModelRegistry,
    runtime: ModelRuntime,
    max_ptbxl_windows: int,
    max_rhythm_windows: int,
    max_beats: int,
    min_usable_seconds: float,
    start_time: datetime | None = None,
    quality_gate_enabled: bool = True,
) -> dict[str, Any]:
    """Build the full ``unified-analysis/v1`` payload.

    ``quality_gate_enabled=False`` exists only for the independent validation
    utility; the API and the stored analysis always leave it at the default.
    """

    # `dsp.extract_signal` returns a plain list; every model helper expects an
    # array, so coerce once at the boundary.
    if raw is not None:
        raw = np.asarray(raw, dtype=np.float64)
        if raw.ndim != 1:
            raw = raw.reshape(-1)

    signal_block = dict(base.get("signal") or {})
    measurements = dict(base.get("measurements") or {})
    dsp_quality = dict(signal_block.get("quality") or {})
    duration = float(signal_block.get("duration_seconds") or 0.0)
    input_source = _input_source(simulation)
    warnings: list[str] = []
    conflicts: list[str] = []
    quality_limitations: list[str] = []

    model_rows = registry.status()
    # Keyed by role: the aggregator asks for "abnormality"/"rhythm"/... because
    # that is the clinical slot, while the artifact id ("ptbxl") is an
    # implementation detail.
    specs = {
        row["role"]: registry.get(row["id"])
        for row in model_rows
        if row.get("role") in {"quality", "abnormality", "rhythm", "pvc", "pac"}
    }
    availability = {row["id"]: (row["available"], row["reason"]) for row in model_rows}

    calibration = _amplitude_calibration(raw)
    lead_status = _lead_status(simulation, specs.get("abnormality"))

    recording = {
        "input_source": input_source,
        "duration_seconds": round(duration, 3),
        "sample_rate_hz": sample_rate_hz,
        "sample_count": int(signal_block.get("sample_count") or 0),
        "chunks": int(signal_block.get("chunks") or 0),
        "analyzed_seconds": 0.0,
        "usable_seconds": 0.0,
        "unusable_seconds": round(duration, 3),
        "usable_percentage": 0.0,
    }

    sections: dict[str, dict[str, Any]] = {}
    models_block: list[dict[str, Any]] = []
    unavailable_models: list[dict[str, str]] = []

    for spec in specs.values():
        available, reason = availability.get(spec.id, (False, "Model not registered."))
        models_block.append(
            _model_block(spec, registry, available=available, reason=reason)
        )
        if not available:
            unavailable_models.append({"role": spec.role, "id": spec.id, "reason": reason})

    # -- input unusable ---------------------------------------------------
    if raw is None or not sample_rate_hz or duration <= 0:
        return _terminal_payload(
            session_id=session_id,
            base=base,
            recording=recording,
            models_block=models_block,
            unavailable_models=unavailable_models,
            specs=specs,
            status="unusable",
            reason="The stored chunks do not supply one complete signal at a single sample rate.",
            schema_version=registry.schema_version,
            pipeline_version=registry.pipeline_version,
            limitations=_limitations(specs),
            warnings=warnings,
            quality_limitations=quality_limitations,
            simulation=simulation,
        )

    # -- Stage 2: quality gate -------------------------------------------
    quality_spec = specs.get("quality")
    if quality_spec is None:
        return _terminal_payload(
            session_id=session_id,
            base=base,
            recording=recording,
            models_block=models_block,
            unavailable_models=unavailable_models,
            specs=specs,
            status="partial",
            reason="The signal-quality model is not registered.",
            schema_version=registry.schema_version,
            pipeline_version=registry.pipeline_version,
            limitations=_limitations(specs),
            warnings=warnings,
            quality_limitations=quality_limitations,
            simulation=simulation,
        )

    gate: QualityGate = assess_quality(
        raw,
        sample_rate_hz,
        dsp_quality=dsp_quality,
        spec=quality_spec,
        runtime=runtime,
        min_usable_seconds=min_usable_seconds,
        start_time=start_time,
        enforce=quality_gate_enabled,
    )
    quality_section = dict(gate.section)
    if not gate.gate_applied:
        warnings.append(
            "Quality gating was bypassed for diagnostics; the downstream model "
            "results are not restricted to clean signal."
        )

    recording.update(
        {
            "analyzed_seconds": gate.usable_seconds,
            "usable_seconds": gate.usable_seconds,
            "unusable_seconds": round(max(0.0, duration - gate.usable_seconds), 3),
            "usable_percentage": quality_section.get("usable_percentage", 0.0),
        }
    )
    signal_block["quality"] = quality_section

    if gate.excluded_regions:
        quality_limitations.append(
            "Excluded {:.1f} s of signal that did not pass the quality gate.".format(
                preprocess.duration_of(gate.excluded_regions)
            )
        )

    if not gate.usable:
        core_reason = (
            "The quality gate left less than the required "
            f"{min_usable_seconds:g} s of usable signal."
            if gate.model_available
            else gate.model_reason
        )
        sections["abnormality"] = _insufficient_section(
            specs.get("abnormality"), "insufficient_data", core_reason
        )
        sections["rhythm"] = _insufficient_section(
            specs.get("rhythm"), "insufficient_data", core_reason
        )
        sections["pvc"] = _insufficient_section(specs.get("pvc"), "insufficient_data", core_reason)
        sections["pac"] = _insufficient_section(specs.get("pac"), "insufficient_data", core_reason)
        sections["beats"] = {"timeline": [], "ambiguous": [], "analyzed_beats": 0}

        fatal = bool(dsp_quality.get("flatline")) or bool(dsp_quality.get("clipping"))
        # A flatline/clipped trace is an unusable recording, not merely a poor
        # one; everything else that fails the usable-seconds minimum is
        # "insufficient_quality". Neither is ever reported as normal.
        status = "unusable" if fatal else "insufficient_quality"
        findings = _findings_for_no_core_result(gate, fatal)
        return _terminal_payload(
            session_id=session_id,
            base=base,
            recording=recording,
            models_block=models_block,
            unavailable_models=unavailable_models,
            specs=specs,
            status=status,
            reason=core_reason,
            schema_version=registry.schema_version,
            pipeline_version=registry.pipeline_version,
            limitations=_limitations(specs),
            warnings=warnings,
            quality_limitations=quality_limitations,
            simulation=simulation,
            sections=sections,
            findings=findings,
            signal_block=signal_block,
        )

    # -- Stage 3: PTB-XL and rhythm, independently ------------------------
    abnormality = _run_abnormality(
        spec=specs.get("abnormality"),
        runtime=runtime,
        registry=registry,
        raw=raw,
        sample_rate_hz=sample_rate_hz,
        regions=gate.usable_regions,
        max_windows=max_ptbxl_windows,
        warnings=warnings,
        lead_status=lead_status,
        calibration=calibration,
    )
    rhythm = _run_rhythm(
        spec=specs.get("rhythm"),
        runtime=runtime,
        registry=registry,
        raw=raw,
        sample_rate_hz=sample_rate_hz,
        regions=gate.usable_regions,
        usable_seconds=gate.usable_seconds,
        max_windows=max_rhythm_windows,
        warnings=warnings,
    )
    sections["abnormality"] = abnormality
    sections["rhythm"] = rhythm
    afib = bool(rhythm.get("afib_detected"))

    # A non-AFib result from a small covered fraction must not be presented as
    # a confident negative. The coverage flag travels to the UI and the PDF.
    coverage = quality_section.get("usable_percentage")
    rhythm["coverage_percentage"] = coverage
    if (
        gate.gate_applied
        and rhythm.get("status") == "non_af"
        and coverage is not None
        and float(coverage) < MIN_RHYTHM_COVERAGE_PERCENT
    ):
        rhythm["coverage_limited"] = True
        rhythm["coverage_reason"] = (
            f"The rhythm model analysed {float(coverage):.1f}% of the recording "
            "after quality gating; a negative AFib result over that fraction is a "
            "limited assessment, not a confirmed negative."
        )
        quality_limitations.append(rhythm["coverage_reason"])

    # -- Stage 4/5: shared beat timeline, PVC and PAC ---------------------
    beat_specs = [spec for spec in (specs.get("pvc"), specs.get("pac")) if spec]
    beats_analyzed = 0
    timeline = beat_module.BeatTimeline()
    if beat_specs:
        # The timeline is shared, so eligibility uses the widest window either
        # model needs; a beat must be inside a usable region for both.
        pre_samples = max(spec.pre_r_samples for spec in beat_specs)
        post_samples = max(spec.post_r_samples for spec in beat_specs)
        peak_samples = list(measurements.get("r_peak_samples") or [])
        if not peak_samples:
            peak_seconds = list(measurements.get("r_peak_seconds") or [])
            peak_samples = [int(round(value * sample_rate_hz)) for value in peak_seconds]
        timeline = beat_module.build_timeline(
            peak_samples,
            source_rate_hz=sample_rate_hz,
            duration_seconds=duration,
            usable_regions=gate.usable_regions,
            start_time=start_time,
            pre_samples=pre_samples,
            post_samples=post_samples,
            model_rate_hz=beat_specs[0].sampling_rate_hz,
        )
        beats_analyzed = len(timeline.analyzed_indexes)
        if beats_analyzed > max_beats:
            del timeline.analyzed_indexes[max_beats:]
            beats_analyzed = max_beats
            warnings.append(_truncation_warning("eligible beats", max_beats))

    beat_signal_250 = None
    pvc_section = _run_beat_model(
        spec=specs.get("pvc"),
        runtime=runtime,
        registry=registry,
        timeline=timeline,
        raw=raw,
        sample_rate_hz=sample_rate_hz,
        key="pvc",
        warnings=warnings,
        beat_signal_250=beat_signal_250,
    )
    if pvc_section.get("_signal") is not None:
        beat_signal_250 = pvc_section.pop("_signal")
    pac_spec = specs.get("pac")
    pvc_spec = specs.get("pvc")
    share_signal = bool(
        beat_signal_250 is not None
        and pvc_spec
        and pac_spec
        and pvc_spec.filter == pac_spec.filter
        and pvc_spec.sampling_rate_hz == pac_spec.sampling_rate_hz
    )
    pac_section = _run_beat_model(
        spec=pac_spec,
        runtime=runtime,
        registry=registry,
        timeline=timeline,
        raw=raw,
        sample_rate_hz=sample_rate_hz,
        key="pac",
        warnings=warnings,
        beat_signal_250=beat_signal_250 if share_signal else None,
    )
    if pac_section.get("_signal") is not None:
        beat_signal_250 = pac_section.pop("_signal")

    beat_module.finalise_classification(timeline)
    ambiguous = [beat for beat in timeline.beats if beat.get("classification") == "ambiguous"]
    for beat in ambiguous:
        conflicts.append(
            f"Beat {beat['beat_index']} at {beat['seconds']:.2f} s is positive for both "
            "PVC and PAC; both probabilities are kept and the beat is not counted "
            "as either."
        )

    pvc_count = sum(1 for beat in timeline.beats if beat.get("classification") == "pvc")
    pac_count = sum(1 for beat in timeline.beats if beat.get("classification") == "pac")
    beats_analyzed = len(timeline.analyzed_indexes)
    pvc_section["beats"] = [
        _beat_row(beat, "pvc")
        for beat in timeline.beats
        if beat.get("classification") == "pvc"
    ]
    pac_section["beats"] = [
        _beat_row(beat, "pac")
        for beat in timeline.beats
        if beat.get("classification") == "pac"
    ]
    for section, count in ((pvc_section, pvc_count), (pac_section, pac_count)):
        section["ambiguous_beats"] = len(ambiguous)
        if section.get("available") and section.get("status") != "unavailable":
            section["analyzed_beats"] = beats_analyzed
            section["count"] = count
            section["burden_percent"] = _burden(count, beats_analyzed)
        else:
            # Missing data stays null, never zero.
            section["analyzed_beats"] = beats_analyzed if beats_analyzed else None
            section["count"] = None
            section["burden_percent"] = None
        section["status"] = _beat_status(section, beats_analyzed, count)

    # AFib context for PAC beats (Case 6): flag, never suppress.
    pac_regions = rhythm.get("regions") or []
    pac_unreliable = 0
    if afib and pac_count:
        for beat in timeline.beats:
            if beat.get("classification") != "pac":
                continue
            if any(
                preprocess.overlaps(region, beat["seconds"], beat["seconds"] + 1e-6)
                for region in pac_regions
            ):
                beat["pac_reliability"] = "reduced_afib_context"
                pac_unreliable += 1
        if pac_unreliable:
            pac_section["afib_context_note"] = (
                f"{pac_unreliable} PAC beat(s) fall inside an AFib-positive region; "
                "RR-based and atrial classification is less reliable there."
            )

    sections["pvc"] = _public_section(pvc_section)
    sections["pac"] = _public_section(pac_section)
    sections["beats"] = {
        "timeline": timeline.beats,
        "ambiguous": [
            {
                "beat_index": beat["beat_index"],
                "seconds": beat["seconds"],
                "pvc_probability": beat.get("pvc_probability"),
                "pac_probability": beat.get("pac_probability"),
                "reason": "both_models_positive",
            }
            for beat in ambiguous
        ],
        "analyzed_beats": beats_analyzed,
        "detected_beats": len(timeline.beats),
    }

    # -- measurements ------------------------------------------------------
    rr = list(measurements.get("rr_intervals_ms") or [])
    heart_rate_min, heart_rate_max = _heart_rate_stats(rr)
    measurements.update(
        {
            "heart_rate_min_bpm": heart_rate_min,
            "heart_rate_max_bpm": heart_rate_max,
            "beats_analyzed": beats_analyzed,
            "source": "validated_beats",
        }
    )

    # -- overall status ----------------------------------------------------
    failed_models = [row for row in models_block if not row["available"]]
    incomplete_sections = [
        section
        for section in (abnormality, rhythm, pvc_section, pac_section)
        if section.get("status") in {"unavailable", "insufficient_data", "limited"}
    ]
    status = (
        "partial" if (failed_models or incomplete_sections or not gate.model_available) else "completed"
    )

    findings = _build_findings(
        gate=gate,
        measurements=measurements,
        abnormality=abnormality,
        rhythm=rhythm,
        pvc=pvc_section,
        pac=pac_section,
        ambiguous=len(ambiguous),
        unavailable=unavailable_models,
        quality_assessed=getattr(gate, "assessed", True),
    )

    warnings.extend(_preprocessing_warnings(specs))
    if afib and abnormality.get("classes", {}).get("NORM", {}).get("positive"):
        warnings.append(
            "PTB-XL reports a NORM pattern while the rhythm model flags AFib. "
            "Both are kept: NORM is limited to the morphology classes the model "
            "learned and does not exclude a rhythm abnormality."
        )

    payload = {
        "session_id": session_id,
        "schema_version": registry.schema_version,
        "pipeline_version": registry.pipeline_version,
        "status": status,
        "recording": recording,
        "signal": signal_block,
        "measurements": measurements,
        "abnormality": abnormality,
        "rhythm": rhythm,
        "pvc": sections["pvc"],
        "pac": sections["pac"],
        "beats": sections["beats"],
        "models": models_block,
        "unavailable_models": unavailable_models,
        "findings": findings,
        "conflicts": conflicts,
        "quality_limitations": quality_limitations,
        "warnings": warnings,
        "limitations": _limitations(specs),
        "model_evaluation": model_evaluation(),
        "recording_evaluation": _recording_evaluation_unavailable(),
        "quality_assessed": getattr(gate, "assessed", True),
        "simulation": simulation,
    }
    return payload


# --- model runners --------------------------------------------------------


def _run_abnormality(
    *,
    spec: ModelSpec | None,
    runtime: ModelRuntime,
    registry: ModelRegistry,
    raw: np.ndarray,
    sample_rate_hz: int,
    regions: list[dict[str, float]],
    max_windows: int,
    warnings: list[str],
    lead_status: str,
    calibration: dict[str, Any],
) -> dict[str, Any]:
    if spec is None:
        return {
            "status": "unavailable",
            "available": False,
            "reason": "No abnormality model is registered.",
        }

    available, reason = runtime.available(spec.id)
    if not available:
        return _unavailable_section(spec, reason)

    if not calibration.get("calibrated"):
        return {
            "status": "limited",
            "available": True,
            "reason": (
                "Morphology assessment was skipped: "
                + str(calibration.get("reason") or "the amplitude unit is unknown")
            ),
            "model": _model_block(spec, registry, available=True, reason=""),
            "classes": {},
            "positive_categories": [],
            "windows": [],
            "lead": spec.lead,
            "lead_status": lead_status,
            "lead_verified": lead_status == "verified",
            "reliability": "not_interpretable",
            "amplitude": calibration,
        }

    try:
        signal = predictors.ptbxl_signal(raw, sample_rate_hz, spec)
        result = predictors.predict_ptbxl(
            spec, runtime, signal, regions, max_windows=max_windows
        )
    except Exception as exc:  # noqa: BLE001
        return _unavailable_section(spec, f"PTB-XL inference failed: {str(exc)[:200]}")

    if result.error:
        return _unavailable_section(spec, f"PTB-XL inference failed: {result.error}")
    if result.truncated:
        warnings.append(_truncation_warning("10 s windows", max_windows))
    if not result.windows:
        return {
            "status": "insufficient_data",
            "available": True,
            "reason": "No complete 10 s window fitted inside a usable region.",
            "model": _model_block(spec, registry, available=True, reason=""),
            "classes": {},
            "positive_categories": [],
            "windows": [],
            "lead": spec.lead,
            "lead_status": lead_status,
            "lead_verified": lead_status == "verified",
            "reliability": "limited_unverified_lead" if lead_status != "verified" else "screening",
            "amplitude": calibration,
        }

    total = len(result.windows)
    classes: dict[str, dict[str, Any]] = {}
    for name in spec.classes:
        values = [row["probabilities"].get(name, 0.0) for row in result.windows]
        mean = _mean(values) or 0.0
        threshold = float(spec.thresholds[name])
        windows_positive = sum(1 for value in values if value >= threshold)
        positive = mean >= threshold and windows_positive >= math.ceil(total / 2)
        classes[name] = {
            "probability": mean,
            "threshold": threshold,
            "positive": positive,
            "windows_positive": windows_positive,
            "windows_total": total,
        }

    # NORM is a diagnostic superclass, not an abnormality. It is reported in
    # `classes` and as `normal_pattern`, but it must never make the section
    # "positive for an abnormality" or override the rhythm model.
    abnormality_categories = [name for name in spec.classes if name != "NORM"]
    positive_categories = [
        name for name in abnormality_categories if classes[name]["positive"]
    ]
    normal_pattern = bool(classes.get("NORM", {}).get("positive"))
    return {
        "status": "positive" if positive_categories else "negative",
        "available": True,
        "reason": "",
        "model": _model_block(spec, registry, available=True, reason=""),
        "classes": classes,
        "positive_categories": positive_categories,
        "normal_pattern": normal_pattern,
        "windows": result.windows,
        "lead": spec.lead,
        "lead_status": lead_status,
        "lead_verified": lead_status == "verified",
        "reliability": "limited_unverified_lead" if lead_status != "verified" else "screening",
        "amplitude": calibration,
        "lead_warning": (
            "This model was trained on PTB-XL lead III and the recording's lead "
            "placement is not verified, so these morphology probabilities are "
            "not reliable clinical findings. A different electrode placement "
            "changes what the model is looking at."
            if lead_status != "verified"
            else ""
        ),
    }


def _run_rhythm(
    *,
    spec: ModelSpec | None,
    runtime: ModelRuntime,
    registry: ModelRegistry,
    raw: np.ndarray,
    sample_rate_hz: int,
    regions: list[dict[str, float]],
    usable_seconds: float,
    max_windows: int,
    warnings: list[str],
) -> dict[str, Any]:
    if spec is None:
        return {
            "status": "unavailable",
            "available": False,
            "reason": "No rhythm model is registered.",
        }

    available, reason = runtime.available(spec.id)
    if not available:
        return _unavailable_section(spec, reason)

    longest = max((item["end_seconds"] - item["start_seconds"] for item in regions), default=0.0)
    if longest < spec.window_seconds:
        return {
            "status": "insufficient_data",
            "available": True,
            "reason": (
                f"The longest usable region is {longest:.1f} s, shorter than the "
                f"{spec.window_seconds:g} s rhythm window."
            ),
            "afib_detected": None,
            "afib_probability": None,
            "model": _model_block(spec, registry, available=True, reason=""),
            "windows": [],
            "regions": [],
            "flagged_seconds": 0.0,
            "flagged_percentage_of_analyzed": 0.0,
        }

    try:
        signal = predictors.rhythm_signal(raw, sample_rate_hz, spec)
        result = predictors.predict_rhythm(
            spec, runtime, signal, regions, max_windows=max_windows
        )
    except Exception as exc:  # noqa: BLE001
        return _unavailable_section(spec, f"Rhythm inference failed: {str(exc)[:200]}")

    if result.error:
        return _unavailable_section(spec, f"Rhythm inference failed: {result.error}")
    if result.truncated:
        warnings.append(_truncation_warning("30 s rhythm windows", max_windows))

    positive_windows = [row for row in result.windows if row["positive"]]
    intervals = [
        (row["start_seconds"], row["end_seconds"]) for row in positive_windows
    ]
    rhythm_regions = preprocess.merge_intervals(intervals)
    flagged_seconds = preprocess.duration_of(rhythm_regions)
    probability = max((row["afib_probability"] for row in result.windows), default=None)
    denominator = usable_seconds if usable_seconds > 0 else 1.0

    return {
        "status": "afib" if positive_windows else "non_af",
        "available": True,
        "reason": "",
        "afib_detected": bool(positive_windows) if result.windows else None,
        "afib_probability": probability,
        "model": _model_block(spec, registry, available=True, reason=""),
        "windows": result.windows,
        "regions": rhythm_regions,
        "flagged_seconds": flagged_seconds,
        "flagged_percentage_of_analyzed": round(
            min(100.0, flagged_seconds / denominator * 100.0), 1
        ),
        "note": (
            "NON_AF does not mean normal sinus rhythm: other abnormalities may "
            "still be present."
        ),
    }


def _run_beat_model(
    *,
    spec: ModelSpec | None,
    runtime: ModelRuntime,
    registry: ModelRegistry,
    timeline: beat_module.BeatTimeline,
    raw: np.ndarray,
    sample_rate_hz: int,
    key: str,
    warnings: list[str],
    beat_signal_250: np.ndarray | None,
) -> dict[str, Any]:
    if spec is None:
        return {
            "status": "unavailable",
            "available": False,
            "reason": f"No {key.upper()} model is registered.",
            "_signal": None,
        }

    available, reason = runtime.available(spec.id)
    if not available:
        section = _unavailable_section(spec, reason)
        section["_signal"] = None
        return section

    if not timeline.analyzed_indexes:
        section = {
            "status": "insufficient_data",
            "available": True,
            "reason": (
                "No eligible heartbeat was fully inside a usable region with both "
                "neighbouring R-peaks."
            ),
            "model": _model_block(spec, registry, available=True, reason=""),
            "count": None,
            "burden_percent": None,
            "analyzed_beats": 0,
            "beats": [],
            "_signal": None,
        }
        return section

    signal = beat_signal_250
    if signal is None:
        try:
            signal = predictors.beat_signal(raw, sample_rate_hz, spec)
        except Exception as exc:  # noqa: BLE001
            section = _unavailable_section(spec, f"Signal preparation failed: {str(exc)[:200]}")
            section["_signal"] = None
            return section

    windows = beat_module.beat_windows(
        signal,
        timeline,
        pre_samples=spec.pre_r_samples,
        post_samples=spec.post_r_samples,
        model_rate_hz=spec.sampling_rate_hz,
    )
    normalized = beat_module.normalized_windows(windows, spec.normalization)
    features = beat_module.rr_feature_matrix(timeline, spec.rr_features or {})

    try:
        probabilities = predictors.predict_beats(spec, runtime, normalized, features)
    except Exception as exc:  # noqa: BLE001
        section = _unavailable_section(spec, f"{key.upper()} inference failed: {str(exc)[:200]}")
        section["_signal"] = signal
        return section

    beat_module.annotate_predictions(
        timeline, probabilities, spec.decision_threshold, key
    )
    return {
        "status": "negative",
        "available": True,
        "reason": "",
        "model": _model_block(spec, registry, available=True, reason=""),
        "count": None,
        "burden_percent": None,
        "analyzed_beats": len(timeline.analyzed_indexes),
        "beats": [],
        "_signal": signal,
    }


# --- payload pieces -------------------------------------------------------


def _beat_row(beat: dict[str, Any], key: str) -> dict[str, Any]:
    """One positive beat for the PVC or PAC section.

    ``key`` is required: both probabilities are present on every analysed beat
    (both models run), so falling back from one to the other would report the
    wrong model's score for a positive beat.
    """

    return {
        "beat_index": beat["beat_index"],
        "sample": beat["sample"],
        "source_sample": beat.get("source_sample"),
        "seconds": beat["seconds"],
        "timestamp": beat.get("timestamp"),
        "probability": beat.get(f"{key}_probability"),
        "threshold": beat.get(f"{key}_threshold"),
        "classification": beat.get("classification"),
        "quality": beat.get("quality"),
    }


def _burden(count: int, analyzed: int) -> float | None:
    if analyzed <= 0:
        return None
    return round(count / analyzed * 100.0, 2)


def _beat_status(section: dict[str, Any], analyzed: int, count: int) -> str:
    if not section.get("available"):
        return "unavailable"
    if analyzed == 0:
        return "insufficient_data"
    return "positive" if count > 0 else "negative"


def _public_section(section: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in section.items() if not key.startswith("_")}


def _insufficient_section(
    spec: ModelSpec | None,
    status: str,
    reason: str,
) -> dict[str, Any]:
    return {
        "status": status,
        "available": spec is not None,
        "reason": reason,
        "model": (
            {
                "id": spec.id,
                "name": spec.name,
                "version": spec.version,
                "sha256": None,
                "available": True,
                "reason": "",
            }
            if spec is not None
            else None
        ),
        "count": None,
        "burden_percent": None,
    }


def _input_source(simulation: dict[str, Any] | None) -> str:
    if not simulation:
        return "device"
    return "csv" if simulation.get("kind") == "csv" else "simulator"


def _limitations(specs: dict[str, ModelSpec]) -> list[str]:
    limitations = list(BASE_LIMITATIONS)
    ptbxl = specs.get("abnormality")
    if ptbxl is not None and ptbxl.lead:
        limitations.append(
            f"The abnormality model was trained on PTB-XL lead {ptbxl.lead}. "
            "Lead placement and amplitude calibration for this recording are "
            "not verified unless explicitly declared, so morphology "
            "probabilities are not reliable clinical findings on their own."
        )
    if any(
        spec.preprocessing_confidence == "inferred"
        for spec in specs.values()
        if spec is not None
    ):
        limitations.append(
            "Some preprocessing details were not shipped with the model artifacts. "
            "The inferred parameters are recorded in ml/registry.json and flagged "
            "on the affected sections."
        )
    return limitations


def _preprocessing_warnings(specs: dict[str, ModelSpec]) -> list[str]:
    warnings: list[str] = []
    for spec in specs.values():
        if spec.preprocessing_confidence == "inferred":
            warnings.append(
                f"{spec.name}: preprocessing was inferred from the exported config "
                "(the training code was not supplied)."
            )
    return warnings


def _findings_for_no_core_result(gate: QualityGate, fatal: bool) -> list[str]:
    findings: list[str] = []
    if fatal:
        findings.append(
            "The recording did not pass the deterministic signal checks (flatline "
            "or clipping), so no cardiac model was run."
        )
    findings.append(
        "Signal quality was insufficient for reliable cardiac analysis; this is "
        "not a normal result."
    )
    findings.extend(gate.reasons[:3])
    return findings


def _build_findings(
    *,
    gate: QualityGate,
    measurements: dict[str, Any],
    abnormality: dict[str, Any],
    rhythm: dict[str, Any],
    pvc: dict[str, Any],
    pac: dict[str, Any],
    ambiguous: int,
    unavailable: list[dict[str, str]],
    quality_assessed: bool = True,
) -> list[str]:
    findings: list[str] = []

    if measurements.get("heart_rate_bpm") is not None:
        findings.append(
            f"Measured heart rate: {measurements['heart_rate_bpm']:.0f} bpm from "
            f"{measurements.get('beats_analyzed', 0)} validated beats."
        )
    findings.append(
        f"Signal quality: {gate.level} ({gate.usable_seconds:.1f} s usable, "
        f"{gate.section.get('usable_percentage', 0.0):.1f}% of the recording)."
    )

    if abnormality.get("status") == "positive":
        categories = ", ".join(abnormality.get("positive_categories") or [])
        findings.append(
            f"Potential cardiac abnormality pattern(s) suggested: {categories}. "
            "These are patterns, not confirmed diagnoses."
        )
    elif abnormality.get("status") == "negative" and abnormality.get("normal_pattern"):
        findings.append(
            "PTB-XL suggests a normal morphology pattern (NORM). This is limited "
            "to the categories the model learned and does not exclude a rhythm "
            "abnormality."
        )
    elif abnormality.get("status") == "negative":
        findings.append(
            "No PTB-XL abnormality pattern crossed its class threshold in the "
            "analyzed windows."
        )
    elif abnormality.get("status") == "limited":
        findings.append(
            "Morphology assessment was limited: "
            + str(abnormality.get("reason") or "the signal is not in calibrated millivolts.")
        )
    elif abnormality.get("status") == "unavailable":
        findings.append(
            f"The abnormality model did not produce a result: {abnormality.get('reason', 'unavailable')}"
        )
    if (
        abnormality.get("status") in {"positive", "negative"}
        and not abnormality.get("lead_verified", False)
    ):
        findings.append(
            "PTB-XL morphology results carry an unverified lead-placement "
            "limitation; they are screening patterns, not reliable clinical "
            "findings."
        )

    if rhythm.get("status") == "afib":
        findings.append(
            "The rhythm model suggests atrial fibrillation in "
            f"{rhythm.get('flagged_percentage_of_analyzed', 0.0):.1f}% of the "
            "analyzed recording time."
        )
    elif rhythm.get("status") == "non_af":
        if rhythm.get("coverage_limited"):
            findings.append(
                str(rhythm.get("coverage_reason"))
                or "The negative rhythm result covers only part of the recording; "
                "this is a limited assessment."
            )
        else:
            findings.append(
                "The rhythm model did not detect an atrial-fibrillation pattern; this "
                "does not exclude other rhythm abnormalities."
            )
    elif rhythm.get("status") == "insufficient_data":
        findings.append(
            "Rhythm analysis was not possible: " + str(rhythm.get("reason") or "")
        )
    elif rhythm.get("status") == "unavailable":
        findings.append(
            f"The rhythm model did not produce a result: {rhythm.get('reason', 'unavailable')}"
        )

    if pvc.get("status") == "positive":
        findings.append(
            f"{pvc['count']} suspected PVC beat(s), estimated burden "
            f"{pvc['burden_percent']:.1f}% of {pvc.get('analyzed_beats', 0)} analyzed beats."
        )
    elif pvc.get("status") == "negative":
        findings.append("No PVC beat crossed the model threshold.")
    elif pvc.get("status") == "unavailable":
        findings.append(
            f"The PVC model did not produce a result: {pvc.get('reason', 'unavailable')}"
        )

    if pac.get("status") == "positive":
        findings.append(
            f"{pac['count']} suspected PAC beat(s), estimated burden "
            f"{pac['burden_percent']:.1f}% of {pac.get('analyzed_beats', 0)} analyzed beats. "
            "The PAC model has low sensitivity; a negative result does not prove "
            "PACs are absent."
        )
    elif pac.get("status") == "negative":
        findings.append(
            "No PAC beat crossed the model threshold. The PAC model has low "
            "sensitivity; a negative result does not prove PACs are absent."
        )
    elif pac.get("status") == "unavailable":
        findings.append(
            f"The PAC model did not produce a result: {pac.get('reason', 'unavailable')}"
        )

    if ambiguous:
        findings.append(
            f"{ambiguous} beat(s) were positive for both PVC and PAC and are "
            "reported as ambiguous rather than counted twice."
        )

    if unavailable:
        findings.append(
            "Unavailable model(s): "
            + ", ".join(sorted({row.get("role", "unknown") for row in unavailable}))
            + ". Their absence is not a negative finding."
        )

    if quality_assessed and _all_negative(abnormality, rhythm, pvc, pac):
        findings.append(ALL_NEGATIVE_SENTENCE)
        findings.append(
            "This does not mean the patient is healthy or that cardiac disease "
            "has been ruled out."
        )
    return findings


def _all_negative(*sections: dict[str, Any]) -> bool:
    for section in sections:
        status = section.get("status")
        if status in {"positive", "afib"}:
            return False
        if status in {"unavailable", "insufficient_data", "limited"}:
            return False
        if section.get("coverage_limited"):
            return False
    return True


def _amplitude_calibration(raw: np.ndarray | None) -> dict[str, Any]:
    """Decide whether the samples look like calibrated millivolts.

    The AD8232 path can deliver raw 10-bit ADC counts (0-1023). Feeding those to
    a model trained on millivolts would silently change every amplitude, so an
    implausible peak-to-peak range is reported instead of being rescaled or
    ignored.
    """

    if raw is None or len(raw) == 0:
        return {
            "calibrated": False,
            "units": "unknown",
            "reason": "No signal was available for amplitude calibration.",
        }

    finite = np.asarray(raw, dtype=np.float64)
    finite = finite[np.isfinite(finite)]
    if finite.size == 0:
        return {
            "calibrated": False,
            "units": "unknown",
            "reason": "The signal contains no finite samples.",
        }

    low = float(np.percentile(finite, 0.1))
    high = float(np.percentile(finite, 99.9))
    peak_to_peak = high - low
    absolute = float(np.percentile(np.abs(finite), 99.0))
    plausible = peak_to_peak <= 30.0 and absolute <= 20.0
    return {
        "calibrated": plausible,
        "units": "mV" if plausible else "unknown",
        "peak_to_peak": round(peak_to_peak, 3),
        "p99_absolute": round(absolute, 3),
        "reason": (
            "The signal range is consistent with millivolts."
            if plausible
            else (
                f"The signal peak-to-peak range is {peak_to_peak:.0f}, which is "
                "not a plausible ECG in millivolts. It may be raw ADC counts; "
                "morphology assessment was skipped rather than treating it as mV."
            )
        ),
    }


def _lead_status(
    simulation: dict[str, Any] | None,
    spec: ModelSpec | None,
) -> str:
    """``verified`` only when the recording explicitly declares the trained lead."""

    if spec is None or not spec.lead:
        return "not_applicable"
    declared = str((simulation or {}).get("lead") or "").strip()
    if declared and declared.lower() == spec.lead.lower():
        return "verified"
    return "unknown"


def _recording_evaluation_unavailable() -> dict[str, Any]:
    """The honest state when no annotation file was supplied for this recording.

    Recording-specific confusion matrices need aligned ground-truth annotations.
    The standalone ``scripts/validate_ml.py`` utility computes them for annotated
    CSV testing; a live or unannotated recording has none, and a matrix is never
    inferred from prediction scores alone.
    """

    return {
        "available": False,
        "reason": (
            "Recording-specific evaluation unavailable — ground truth "
            "annotations required."
        ),
        "models": {},
    }


def _terminal_payload(
    *,
    session_id: str,
    base: dict[str, Any],
    recording: dict[str, Any],
    models_block: list[dict[str, Any]],
    unavailable_models: list[dict[str, str]],
    specs: dict[str, ModelSpec],
    status: str,
    reason: str,
    schema_version: str,
    pipeline_version: str,
    limitations: list[str],
    warnings: list[str],
    quality_limitations: list[str],
    simulation: dict[str, Any] | None,
    sections: dict[str, Any] | None = None,
    findings: list[str] | None = None,
    signal_block: dict[str, Any] | None = None,
) -> dict[str, Any]:
    sections = sections or {}
    for role in ("abnormality", "rhythm", "pvc", "pac"):
        if role not in sections:
            sections[role] = _insufficient_section(
                specs.get(role), "unavailable" if specs.get(role) is None else "insufficient_data", reason
            )
    if "beats" not in sections:
        sections["beats"] = {"timeline": [], "ambiguous": [], "analyzed_beats": 0}

    return {
        "session_id": session_id,
        "schema_version": schema_version,
        "pipeline_version": pipeline_version,
        "status": status,
        "recording": recording,
        "signal": signal_block or base.get("signal") or {},
        "measurements": base.get("measurements") or {},
        "abnormality": sections["abnormality"],
        "rhythm": sections["rhythm"],
        "pvc": sections["pvc"],
        "pac": sections["pac"],
        "beats": sections["beats"],
        "models": models_block,
        "unavailable_models": unavailable_models,
        "findings": findings or [reason],
        "conflicts": [],
        "quality_limitations": quality_limitations,
        "warnings": warnings,
        "limitations": limitations,
        "model_evaluation": model_evaluation(),
        "recording_evaluation": _recording_evaluation_unavailable(),
        "quality_assessed": True,
        "simulation": simulation,
    }


__all__ = ["ALL_NEGATIVE_SENTENCE", "BASE_LIMITATIONS", "aggregate"]
