"""Analysis endpoints.

Two modes:

* ``POST /sessions/{id}/analysis`` runs DSP + CNN classification + AI advisory
  and stores a versioned result plus a queryable ``ml_predictions`` row. It is
  refused while the session is active.
* ``GET /sessions/{id}/analysis/live`` computes the same DSP measurements on the
  stored chunks without persisting anything and without running the CNN or the
  advisor, so the monitor can poll it every few seconds.

All endpoints require a user token and go through the same viewer check as the
waveform reads.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.analysis import run_analysis
from app.core.security import UserPrincipal, require_user
from app.ml.comparison import analysis_mode, build_comparison
from app.db import get_session
from app.errors import APIError
from app.models import (
    AnalysisResult,
    ECGChunk,
    KnownSession,
    MLPrediction,
    SessionAnnotation,
    SimulationRun,
)
from app.registry import require_viewer
from app.schemas import (
    AnalysisResponse,
    AnalysisRunRequest,
    MLPredictionListResponse,
    MLPredictionRecord,
)

router = APIRouter(tags=["analysis"])


async def _chunks(session: AsyncSession, session_id: uuid.UUID) -> list[dict]:
    rows = list(
        await session.scalars(
            select(ECGChunk)
            .where(ECGChunk.session_id == session_id)
            .order_by(ECGChunk.chunk_index)
        )
    )
    return [
        {
            "chunk_index": row.chunk_index,
            "sample_rate_hz": row.sample_rate_hz,
            "start_time": row.start_time,
            "samples": row.samples,
        }
        for row in rows
    ]


async def _simulation_context(
    session: AsyncSession, session_id: uuid.UUID
) -> dict | None:
    """Provenance for a recording the built-in simulator produced.

    Read from the latest `simulation_runs` row rather than from the in-memory
    manager, so the label survives a restart and is available when the analysis
    runs after the stream has stopped.
    """
    run = await session.scalar(
        select(SimulationRun)
        .where(SimulationRun.session_id == session_id)
        .order_by(SimulationRun.started_at.desc())
        .limit(1)
    )
    if run is None:
        return None
    return {
        "kind": "csv" if run.scenario == "csv" else "scenario",
        "scenario": run.scenario,
        "label": run.label,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "stopped_at": run.stopped_at.isoformat() if run.stopped_at else None,
        "chunks_sent": run.chunks_sent,
    }


def _summary_code(payload: dict) -> tuple[str | None, str | None, float | None]:
    """One compact finding code for the queryable projection.

    The full per-class detail stays in the JSON snapshot; this is only for
    filtering and list views. ``None`` means "no single code applies", never
    "normal".
    """

    abnormality = payload.get("abnormality") or {}
    rhythm = payload.get("rhythm") or {}
    pvc = payload.get("pvc") or {}
    pac = payload.get("pac") or {}

    afib = rhythm.get("status") == "afib"
    abnormal = abnormality.get("status") == "positive"
    pvc_positive = pvc.get("status") == "positive"
    pac_positive = pac.get("status") == "positive"

    if afib and abnormal:
        return (
            "afib_and_abnormality",
            "Suspected AFib with an abnormality pattern",
            rhythm.get("afib_probability"),
        )
    if afib:
        return "afib", "Suspected atrial fibrillation", rhythm.get("afib_probability")
    if abnormal:
        categories = abnormality.get("positive_categories") or []
        classes = abnormality.get("classes") or {}
        probability = None
        if categories:
            probability = (classes.get(categories[0]) or {}).get("probability")
        return "abnormality", "Potential " + ", ".join(categories) + " pattern", probability
    if pvc_positive and pac_positive:
        return "pvc_and_pac", "Suspected PVC and PAC beats", None
    if pvc_positive:
        return "pvc", "Suspected PVC beats", None
    if pac_positive:
        return "pac", "Suspected PAC beats", None

    statuses = {
        section.get("status")
        for section in (abnormality, rhythm, pvc, pac)
        if section.get("status") not in {None, "unavailable"}
    }
    if statuses and statuses <= {"negative", "non_af"}:
        return "normal", "No abnormality detected", None
    return None, None, None


def _prediction_row(
    *,
    session_id: uuid.UUID,
    analysis_result_id: uuid.UUID,
    version: int,
    payload: dict,
    created_at: datetime,
) -> MLPrediction:
    """Project the stored JSON payload into the queryable ML record."""

    signal = payload.get("signal") or {}
    quality = signal.get("quality") or {}
    measurements = payload.get("measurements") or {}
    abnormality = payload.get("abnormality") or {}
    rhythm = payload.get("rhythm") or {}
    pvc = payload.get("pvc") or {}
    pac = payload.get("pac") or {}
    beats = payload.get("beats") or {}
    advice = payload.get("advice") or {}
    models = payload.get("models") or []

    code, label, confidence = _summary_code(payload)
    window_count = (
        len(abnormality.get("windows") or [])
        + len(rhythm.get("windows") or [])
        + len(quality.get("windows") or [])
    )

    model_names = [
        row.get("name") for row in models if row.get("name") and row.get("available")
    ]

    return MLPrediction(
        session_id=session_id,
        analysis_result_id=analysis_result_id,
        analysis_version=version,
        pipeline_version=(payload.get("pipeline_version") or None),
        model_name=(" + ".join(model_names)[:100] or None),
        model_version=(payload.get("pipeline_version") or None),
        model_sha256=None,
        predicted_class=code,
        predicted_label=label,
        confidence=confidence,
        quality_status=(quality.get("status") or None),
        quality_score=quality.get("score"),
        usable_percentage=quality.get("usable_percentage"),
        heart_rate_bpm=measurements.get("heart_rate_bpm"),
        afib_detected=rhythm.get("afib_detected"),
        afib_probability=rhythm.get("afib_probability"),
        pvc_count=pvc.get("count"),
        pac_count=pac.get("count"),
        ambiguous_beat_count=(
            len(beats.get("ambiguous") or []) if beats else None
        ),
        window_count=window_count,
        signal_duration_seconds=signal.get("duration_seconds"),
        advisor_provider=(advice.get("provider") or None),
        advice_risk_level=(advice.get("risk_level") or None),
        ml={
            "schema_version": payload.get("schema_version"),
            "pipeline_version": payload.get("pipeline_version"),
            "status": payload.get("status"),
            "abnormality": abnormality,
            "rhythm": rhythm,
            "pvc": pvc,
            "pac": pac,
            "models": models,
            "unavailable_models": payload.get("unavailable_models") or [],
        },
        advice=advice,
        created_at=created_at,
    )


@router.post("/sessions/{session_id}/analysis", response_model=AnalysisResponse)
async def create_analysis(
    session_id: uuid.UUID,
    user: UserPrincipal = Depends(require_user),
    session: AsyncSession = Depends(get_session),
    options: AnalysisRunRequest | None = None,
) -> AnalysisResponse:
    known = await require_viewer(session, session_id, user)
    if known.status == "active":
        raise APIError(
            status_code=409,
            detail="Stop the recording before running the analysis.",
            code="session_active",
        )

    apply_quality_gate = True if options is None else options.apply_quality_gate
    chunks = await _chunks(session, session_id)
    simulation = await _simulation_context(session, session_id)
    annotation = await session.get(SessionAnnotation, session_id)
    annotation_text = annotation.content if annotation is not None else None

    # Quality gating is mandatory for a device recording. Disabling it is a
    # research/simulation option, enforced here rather than only in the UI.
    if not apply_quality_gate and simulation is None:
        raise APIError(
            status_code=422,
            detail=(
                "The signal-quality gate can only be disabled for a simulator or "
                "CSV research recording. Clinical device recordings always use it."
            ),
            code="quality_gate_required",
        )

    # DSP scanning and a CPU CNN pass are blocking work. Running them on the
    # event loop would stall every websocket and ingest request for the
    # duration of the analysis.
    payload = await run_in_threadpool(
        run_analysis,
        str(session_id),
        chunks,
        simulation=simulation,
        include_ml=True,
        include_advice=True,
        ignore_quality_gate=not apply_quality_gate,
        annotation_text=annotation_text,
    )

    # Attach a comparison with the most recent run of the other mode. This is a
    # read of stored payloads, not a second inference pass.
    previous_rows = list(
        await session.scalars(
            select(AnalysisResult)
            .where(AnalysisResult.session_id == session_id)
            .order_by(AnalysisResult.version.desc())
            .limit(10)
        )
    )
    current_mode = analysis_mode(payload)
    previous = next(
        (
            row.analysis
            for row in previous_rows
            if analysis_mode(row.analysis or {}) != current_mode
        ),
        None,
    )
    payload["comparison"] = build_comparison(
        current=payload,
        previous=previous,
        annotation_text=annotation_text,
    )

    version = (
        await session.scalar(
            select(func.max(AnalysisResult.version)).where(
                AnalysisResult.session_id == session_id
            )
        )
        or 0
    ) + 1
    payload["analysis_version"] = version
    payload["session_id"] = str(session_id)

    record = AnalysisResult(
        session_id=session_id,
        version=version,
        status=payload["status"],
        model_version=(payload.get("pipeline_version") or None),
        analysis=payload,
    )
    session.add(record)
    await session.flush()

    created_at = datetime.now(timezone.utc)
    session.add(
        _prediction_row(
            session_id=session_id,
            analysis_result_id=record.id,
            version=version,
            payload=payload,
            created_at=created_at,
        )
    )
    await session.commit()
    return AnalysisResponse(**payload)


@router.get("/sessions/{session_id}/analysis", response_model=AnalysisResponse)
async def get_analysis(
    session_id: uuid.UUID,
    user: UserPrincipal = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> AnalysisResponse:
    await require_viewer(session, session_id, user)
    record = await session.scalar(
        select(AnalysisResult)
        .where(AnalysisResult.session_id == session_id)
        .order_by(AnalysisResult.version.desc())
        .limit(1)
    )
    if record is None:
        raise APIError(
            status_code=404,
            detail="Analysis has not run for this session.",
            code="not_found",
        )
    return AnalysisResponse(**record.analysis)


@router.get("/sessions/{session_id}/analysis/live", response_model=AnalysisResponse)
async def live_analysis(
    session_id: uuid.UUID,
    user: UserPrincipal = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> AnalysisResponse:
    """Unpersisted measurements for the monitor.

    This is intentionally the same DSP as the stored analysis. The CNN and the
    advisory are skipped: polling them every four seconds would burn CPU and,
    once a real AI API is connected, API quota. Nothing is written, so polling
    never creates a version, a prediction row or a duplicate report.
    """
    await require_viewer(session, session_id, user)
    chunks = await _chunks(session, session_id)
    simulation = await _simulation_context(session, session_id)
    payload = await run_in_threadpool(
        run_analysis,
        str(session_id),
        chunks,
        simulation=simulation,
        include_ml=False,
        include_advice=False,
    )
    payload["analysis_version"] = 0
    payload["session_id"] = str(session_id)
    return AnalysisResponse(**payload)


@router.get(
    "/sessions/{session_id}/ml-predictions",
    response_model=MLPredictionListResponse,
)
async def list_ml_predictions(
    session_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=200),
    user: UserPrincipal = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> MLPredictionListResponse:
    """Every stored classification/advisory run for a session, newest first.

    This is the audit/history view of the storage the analysis pipeline writes.
    It is also the endpoint a future "regenerate advice" action can read.
    """
    await require_viewer(session, session_id, user)
    rows = list(
        await session.scalars(
            select(MLPrediction)
            .where(MLPrediction.session_id == session_id)
            .order_by(MLPrediction.created_at.desc())
            .limit(limit)
        )
    )
    return MLPredictionListResponse(
        session_id=session_id,
        count=len(rows),
        predictions=[
            MLPredictionRecord(
                id=row.id,
                session_id=row.session_id,
                analysis_version=row.analysis_version,
                created_at=row.created_at,
                pipeline_version=row.pipeline_version,
                model_name=row.model_name,
                model_version=row.model_version,
                model_sha256=row.model_sha256,
                predicted_class=row.predicted_class,
                predicted_label=row.predicted_label,
                confidence=row.confidence,
                quality_status=row.quality_status,
                quality_score=row.quality_score,
                usable_percentage=row.usable_percentage,
                heart_rate_bpm=row.heart_rate_bpm,
                afib_detected=row.afib_detected,
                afib_probability=row.afib_probability,
                pvc_count=row.pvc_count,
                pac_count=row.pac_count,
                ambiguous_beat_count=row.ambiguous_beat_count,
                window_count=row.window_count,
                signal_duration_seconds=row.signal_duration_seconds,
                advisor_provider=row.advisor_provider,
                advice_risk_level=row.advice_risk_level,
                ml=row.ml or {},
                advice=row.advice or {},
            )
            for row in rows
        ],
    )
