"""Analysis orchestration: FastAPI computes, Django stores the snapshot."""

import logging

from django.utils import timezone

from .models import Session, SessionAnalysis
from . import telemetry

logger = logging.getLogger(__name__)

#: The unified pipeline statuses that map straight onto a stored column value.
_REMOTE_STATUS_MAP = {
    "partial": SessionAnalysis.Status.PARTIAL,
    "insufficient_quality": SessionAnalysis.Status.INSUFFICIENT_QUALITY,
    "unusable": SessionAnalysis.Status.UNUSABLE,
    "unavailable": SessionAnalysis.Status.UNAVAILABLE,
    "failed": SessionAnalysis.Status.FAILED,
}


def store_analysis(session: Session, payload: dict) -> SessionAnalysis:
    """Persist one FastAPI analysis response against the session.

    The unified contract carries an explicit ``status``; a model that could not
    run makes the whole analysis ``partial`` and an excluded/unusable signal is
    never silently promoted to ``completed``. The pre-five-model ``ml``/``ai``
    field stays readable so an old stored analysis still renders.
    """
    signal = payload.get("signal") or {}
    ml = payload.get("ml") or payload.get("ai") or {}

    remote_status = str(payload.get("status") or "completed").lower()
    quality = signal.get("quality") or {}
    if remote_status in _REMOTE_STATUS_MAP:
        analysis_status = _REMOTE_STATUS_MAP[remote_status]
    elif remote_status == "completed" and quality.get("usable") is False:
        # Old payloads had no explicit insufficient/unusable status, so the
        # quality flag was the only signal. Keep that safety net.
        analysis_status = SessionAnalysis.Status.UNUSABLE
    else:
        analysis_status = SessionAnalysis.Status.COMPLETED

    # The unified payload names the whole pipeline version; older payloads only
    # carried the single CNN version.
    model_version = payload.get("pipeline_version") or ml.get("model_version") or ""
    model_version = str(model_version)[:100]

    analysis, _ = SessionAnalysis.objects.update_or_create(
        session=session,
        defaults={
            "status": analysis_status,
            "result": payload,
            "model_version": model_version,
            "analyzed_at": timezone.now(),
            "error": "",
        },
    )

    changed: list[str] = []
    sample_rate = signal.get("sample_rate_hz")
    if sample_rate and session.sample_rate_hz != sample_rate:
        session.sample_rate_hz = sample_rate
        changed.append("sample_rate_hz")
    duration = signal.get("duration_seconds")
    if duration is not None and session.recorded_duration_seconds is None:
        session.recorded_duration_seconds = max(0.0, float(duration))
        changed.append("recorded_duration_seconds")
    if changed:
        session.save(update_fields=[*changed, "updated_at"])

    return analysis


def mark_failed(session: Session, message: str) -> SessionAnalysis:
    analysis, _ = SessionAnalysis.objects.update_or_create(
        session=session,
        defaults={
            "status": SessionAnalysis.Status.FAILED,
            "result": {},
            "model_version": "",
            "analyzed_at": timezone.now(),
            "error": message[:2000],
        },
    )
    return analysis


def run_and_store(
    session: Session, *, apply_quality_gate: bool = True
) -> SessionAnalysis:
    """Run analysis through FastAPI and store it.

    An active session is refused: a moving recording is not a stable analysis
    target, and the operator should stop it first. The view translates this into
    a 400.
    """
    if session.status == Session.Status.ACTIVE:
        raise ValueError("Stop the recording before running the analysis.")

    # Repair a stale registry entry before asking for analysis. A completed
    # recording must not be refused as active because FastAPI missed the stop.
    telemetry.sync_session(session)
    try:
        payload = telemetry.run_analysis(
            str(session.id), apply_quality_gate=apply_quality_gate
        )
    except telemetry.TelemetryError as exc:
        logger.warning("Analysis failed for session %s: %s", session.id, exc)
        return mark_failed(session, str(exc))

    expected_mode = "clinical" if apply_quality_gate else "research_ungated"
    if payload.get("analysis_mode", "clinical") != expected_mode:
        return mark_failed(session, "Compute service returned the wrong analysis mode. Restart the compute service and retry.")
    return store_analysis(session, payload)
