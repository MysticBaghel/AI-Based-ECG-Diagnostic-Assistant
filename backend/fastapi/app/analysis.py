"""Analysis orchestration.

The pipeline is staged so each part can fail independently:

1. deterministic DSP always runs and produces measurements plus a quality score;
2. the five-model pipeline runs on usable signal only (quality gate first);
3. the advisory layer turns the stored result into plain-language wording;
4. every stage's outcome - including "unavailable", "insufficient data" and why -
   is stored.

No stage fabricates the output of a later stage.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from app.ai.advisory import advise, build_request, unavailable_advice
from app.core.config import (
    ECG_MAX_BEATS,
    ECG_MAX_PTBXL_WINDOWS,
    ECG_MAX_RHYTHM_WINDOWS,
    ECG_MIN_USABLE_SECONDS,
    MIN_ANALYSIS_SECONDS,
    MIN_SIGNAL_QUALITY,
)
from app.dsp import analyse_chunks, extract_signal
from app.inference import get_inference_service
from app.ml.contract import unavailable_payload

logger = logging.getLogger(__name__)

PREVIEW_REASON = (
    "The live preview reports deterministic DSP measurements only; the five "
    "ECG models run when the recording is analysed."
)
DISABLED_REASON = (
    "The five-model ECG pipeline is disabled on this deployment "
    "(ECG_MODELS_ENABLED=false). No model result was produced."
)


def _simulation_finding(simulation: dict | None) -> str | None:
    """The demonstration-data sentence every simulated analysis must carry."""

    if not simulation:
        return None
    if simulation.get("kind") == "csv":
        return (
            "Demonstration data: this recording was replayed from the uploaded "
            f"file {simulation.get('label', 'CSV')!r}, not recorded from a patient."
        )
    return (
        "Demonstration data: this recording was streamed by the built-in "
        f"simulator ({simulation.get('label', simulation.get('scenario'))} "
        "scenario), not recorded from a patient."
    )


def _with_timing(payload: dict, started: float) -> dict:
    payload["analyzed_at"] = datetime.now(timezone.utc).isoformat()
    payload["analysis_duration_seconds"] = round(time.perf_counter() - started, 2)
    return payload


def run_analysis(
    session_id: str,
    chunks: list[dict],
    *,
    simulation: dict | None = None,
    include_ml: bool = True,
    include_advice: bool = True,
    ignore_quality_gate: bool = False,
    annotation_text: str | None = None,
) -> dict:
    """Run the full pipeline and return the payload stored in the database.

    ``include_ml`` and ``include_advice`` exist for the live monitor: recomputing
    five models and an advisory on every poll would be wasteful and could
    overload an external AI API. The stored analysis always runs both.

    ``ignore_quality_gate`` is a development/diagnostic switch used by
    ``scripts/validate_ml.py`` to compare gated and ungated inference. It is
    never set by the API routes.

    ``annotation_text`` is an optional ground-truth CSV already stored for the
    recording. When present, the payload carries a recording-specific
    evaluation computed from the same predictions; it never replaces the
    historical test-set evaluation.
    """

    started = time.perf_counter()

    result = analyse_chunks(
        chunks,
        min_quality=MIN_SIGNAL_QUALITY,
        min_seconds=MIN_ANALYSIS_SECONDS,
    )
    if simulation is not None:
        result["simulation"] = simulation
    result["session_id"] = session_id

    service = get_inference_service()
    raw_samples, sample_rate = extract_signal(chunks)

    if not include_ml:
        payload = unavailable_payload(
            session_id=session_id,
            base=result,
            simulation=simulation,
            registry=service.registry,
            reason=PREVIEW_REASON,
            status=result.get("status"),
        )
    elif not service.enabled:
        payload = unavailable_payload(
            session_id=session_id,
            base=result,
            simulation=simulation,
            registry=service.registry,
            reason=DISABLED_REASON,
            status="partial",
        )
    elif not service.status.runtime_available:
        # TensorFlow (and therefore NumPy/SciPy) is not installed. Do not try to
        # import the pipeline module: answer with an explicit partial analysis
        # instead of failing the request.
        payload = unavailable_payload(
            session_id=session_id,
            base=result,
            simulation=simulation,
            registry=service.registry,
            reason=service.status.runtime_reason
            or "The TensorFlow runtime is not installed.",
            status="partial",
        )
    else:
        # Imported lazily: app.ml.aggregate pulls in NumPy/SciPy/TensorFlow, and
        # the API must still start (and answer /health) without the ML extras.
        from app.ml.aggregate import aggregate
        from app.ml.preprocess import parse_start_time

        payload = aggregate(
            session_id=session_id,
            base=result,
            chunks=chunks,
            raw=raw_samples if raw_samples else None,
            sample_rate_hz=sample_rate,
            simulation=simulation,
            registry=service.registry,
            runtime=service.runtime,
            max_ptbxl_windows=ECG_MAX_PTBXL_WINDOWS,
            max_rhythm_windows=ECG_MAX_RHYTHM_WINDOWS,
            max_beats=ECG_MAX_BEATS,
            min_usable_seconds=ECG_MIN_USABLE_SECONDS,
            start_time=parse_start_time(chunks),
            quality_gate_enabled=not ignore_quality_gate,
        )

    payload["session_id"] = session_id
    payload["analysis_mode"] = (
        "research_ungated" if ignore_quality_gate else "clinical"
    )
    payload["quality_gate_applied"] = not ignore_quality_gate
    payload["quality_assessed"] = not ignore_quality_gate
    payload["findings"] = list(payload.get("findings") or [])
    payload["limitations"] = list(payload.get("limitations") or [])
    if ignore_quality_gate:
        payload["findings"].insert(
            0,
            "Experimental mode — Signal Quality Assessment Disabled. The "
            "quality model did not run; all four screening models analysed the "
            "complete recording. Results are experimental and not suitable for "
            "clinical interpretation.",
        )
        payload["limitations"].insert(
            0,
            "Experimental mode is not clinical screening: signal quality was "
            "not assessed, so noisy signal is included in the model predictions. "
            "Results are not suitable for clinical interpretation.",
        )
    demonstration = _simulation_finding(simulation)
    if demonstration:
        payload["findings"].insert(0, demonstration)
    payload.setdefault("quality_limitations", [])
    payload.setdefault("warnings", [])
    payload.setdefault("conflicts", [])
    payload.setdefault("unavailable_models", [])

    if annotation_text:
        try:
            from app.ml.recording_eval import evaluate_recording, parse_annotations

            annotations, kind = parse_annotations(annotation_text)
            payload["recording_evaluation"] = evaluate_recording(
                payload, annotations, kind
            )
        except Exception as exc:  # noqa: BLE001 - an annotation must not fail analysis
            payload["recording_evaluation"] = {
                "available": False,
                "reason": f"The annotation file could not be evaluated: {str(exc)[:200]}",
                "models": {},
            }

    if include_advice:
        payload["advice"] = advise(payload)
    else:
        payload["advice"] = unavailable_advice(
            "disabled",
            "The AI advisory is not run for the live preview; run the stored "
            "analysis to generate it.",
            build_request(payload),
        )

    return _with_timing(payload, started)


__all__ = ["DISABLED_REASON", "PREVIEW_REASON", "run_analysis"]
