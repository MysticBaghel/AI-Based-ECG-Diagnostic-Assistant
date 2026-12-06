"""Analysis API: storage, live preview, model unavailability and idempotency."""

import asyncio
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.models import AnalysisResult, ECGChunk, KnownSession, MLPrediction, SimulationRun

from conftest import SESSION_ID, bearer, issue_user_token


def _token(role="operator", user_id=2):
    return bearer(issue_user_token(user_id, role))


def _add_chunks(session_factory, *, status="completed", samples=None):
    from test_dsp import synthetic_ecg

    values = samples or synthetic_ecg(bpm=72, seconds=12)

    async def _create():
        async with session_factory() as session:
            known = await session.get(KnownSession, SESSION_ID)
            known.status = status
            session.add(
                ECGChunk(
                    id=uuid.uuid4(),
                    session_id=SESSION_ID,
                    device_id=known.device_id,
                    start_time=known.registered_at,
                    sample_rate_hz=200,
                    samples=values,
                    sample_count=len(values),
                    chunk_index=0,
                )
            )
            await session.commit()

    asyncio.run(_create())


def _rows(session_factory, model):
    async def _read():
        async with session_factory() as session:
            return list(await session.scalars(select(model)))

    return asyncio.run(_read())


def _unified_payload() -> dict:
    """A complete v2 payload with one AFib finding and one PVC beat."""

    return {
        "status": "completed",
        "schema_version": "unified-analysis/v1",
        "pipeline_version": "ecg-multimodel-1.0.0",
        "recording": {
            "input_source": "device",
            "duration_seconds": 12.0,
            "sample_rate_hz": 200,
            "sample_count": 2400,
            "chunks": 1,
            "analyzed_seconds": 12.0,
            "usable_seconds": 12.0,
            "unusable_seconds": 0.0,
            "usable_percentage": 100.0,
        },
        "signal": {
            "sample_rate_hz": 200,
            "sample_count": 2400,
            "duration_seconds": 12.0,
            "chunks": 1,
            "filtering_note": "",
            "quality": {
                "status": "good",
                "usable": True,
                "score": 91.0,
                "level": "good",
                "reasons": ["All quality windows are clean."],
                "flatline": False,
                "clipping": False,
                "missing_samples": 0,
                "usable_seconds": 12.0,
                "unusable_seconds": 0.0,
                "usable_percentage": 100.0,
                "usable_regions": [{"start_seconds": 0.0, "end_seconds": 12.0}],
                "excluded_regions": [],
                "windows": [],
                "source": "model",
                "model": {"id": "quality", "available": True, "reason": ""},
            },
        },
        "measurements": {
            "heart_rate_bpm": 88.0,
            "heart_rate_min_bpm": 80.0,
            "heart_rate_max_bpm": 96.0,
            "rr_intervals_ms": [680.0] * 8,
            "rr_mean_ms": 680.0,
            "rr_std_ms": 20.0,
            "rmssd_ms": 14.0,
            "pnn50_percent": 0.0,
            "beats_detected": 9,
            "beats_analyzed": 8,
            "r_peak_seconds": [0.5, 1.2, 1.9],
            "r_peak_samples": [100, 240, 380],
            "source": "validated_beats",
        },
        "abnormality": {
            "status": "negative",
            "available": True,
            "reason": "",
            "classes": {
                "NORM": {
                    "probability": 0.4,
                    "threshold": 0.3298,
                    "positive": True,
                    "windows_positive": 1,
                    "windows_total": 1,
                },
                "CD": {
                    "probability": 0.6,
                    "threshold": 0.7943,
                    "positive": False,
                    "windows_positive": 0,
                    "windows_total": 1,
                },
            },
            "positive_categories": [],
            "normal_pattern": True,
            "windows": [],
            "lead": "III",
            "lead_warning": "Lead III warning.",
        },
        "rhythm": {
            "status": "afib",
            "available": True,
            "reason": "",
            "afib_detected": True,
            "afib_probability": 0.91,
            "model": {"id": "rhythm", "available": True, "reason": ""},
            "windows": [
                {
                    "start_seconds": 0.0,
                    "end_seconds": 30.0,
                    "afib_probability": 0.91,
                    "positive": True,
                    "threshold": 0.0678,
                }
            ],
            "regions": [{"start_seconds": 0.0, "end_seconds": 30.0}],
            "flagged_seconds": 30.0,
            "flagged_percentage_of_analyzed": 100.0,
            "note": "NON_AF does not mean normal sinus rhythm.",
        },
        "pvc": {
            "status": "positive",
            "available": True,
            "reason": "",
            "count": 2,
            "burden_percent": 25.0,
            "analyzed_beats": 8,
            "ambiguous_beats": 0,
            "beats": [{"beat_index": 3, "sample": 400, "seconds": 2.0, "probability": 0.9}],
        },
        "pac": {
            "status": "insufficient_data",
            "available": True,
            "reason": "No eligible heartbeat.",
            "count": None,
            "burden_percent": None,
            "analyzed_beats": 0,
            "beats": [],
        },
        "beats": {"timeline": [], "ambiguous": [], "analyzed_beats": 8, "detected_beats": 9},
        "models": [
            {"id": "quality", "role": "quality", "name": "ECG_Signal_Quality_CNN", "version": "1.0", "available": True, "reason": ""},
            {"id": "rhythm", "role": "rhythm", "name": "ECG_Rhythm_Model_V2", "version": "2.0", "available": True, "reason": ""},
        ],
        "unavailable_models": [],
        "findings": ["The rhythm model suggests atrial fibrillation."],
        "conflicts": [],
        "quality_limitations": [],
        "warnings": [],
        "limitations": ["Screening aid only."],
        "simulation": None,
    }


def test_analysis_runs_stores_and_is_returned(scoped_client, known_session, session_factory):
    _add_chunks(session_factory)

    response = scoped_client.post(
        f"/sessions/{known_session}/analysis", headers=_token()
    )

    assert response.status_code == 200
    body = response.json()
    # The models directory is deliberately absent in tests: the analysis must be
    # honest about that instead of inventing a normal result.
    assert body["status"] == "partial"
    assert body["signal"]["quality"]["usable"] is True
    assert body["signal"]["quality"]["source"] == "dsp"
    assert body["measurements"]["heart_rate_bpm"] is not None
    assert body["analysis_version"] == 1
    assert body["abnormality"]["status"] == "unavailable"
    assert body["abnormality"]["available"] is False
    assert body["rhythm"]["status"] == "unavailable"
    assert body["pvc"]["count"] is None
    assert body["pac"]["count"] is None
    assert body["advice"]["available"] is True
    # Every model was unavailable, so the advice says exactly that rather than
    # treating the absence of a finding as a negative result.
    assert body["advice"]["case"] == "unavailable"
    assert body["advice"]["risk_level"] == "unknown"
    assert body["advice"]["recommendations"]
    # The legacy block is not written by the new pipeline.
    assert body.get("ml") is None

    stored_response = scoped_client.get(
        f"/sessions/{known_session}/analysis", headers=_token()
    )
    assert stored_response.status_code == 200
    stored = stored_response.json()
    assert stored["analysis_version"] == 1
    assert stored["advice"]["case"] == "unavailable"

    assert len(_rows(session_factory, AnalysisResult)) == 1
    predictions = _rows(session_factory, MLPrediction)
    assert len(predictions) == 1
    record = predictions[0]
    assert record.analysis_version == 1
    assert record.predicted_class is None
    assert record.pvc_count is None
    assert record.advisor_provider == "template"
    assert record.advice["case"] == "unavailable"
    assert record.ml["pipeline_version"] == "ecg-multimodel-1.0.0"


def test_a_complete_payload_is_projected_and_advised(
    scoped_client, known_session, session_factory, monkeypatch
):
    """Route wiring with a canned unified payload (no weights involved)."""

    import app.ml.aggregate as aggregate_module

    payload = _unified_payload()
    monkeypatch.setattr(aggregate_module, "aggregate", lambda **kwargs: dict(payload))
    _add_chunks(session_factory)

    response = scoped_client.post(
        f"/sessions/{known_session}/analysis", headers=_token()
    )
    assert response.status_code == 200
    body = response.json()

    assert body["status"] == "completed"
    assert body["rhythm"]["afib_detected"] is True
    assert body["pvc"]["count"] == 2
    assert body["pac"]["count"] is None
    assert body["advice"]["case"] == "afib"
    assert body["advice"]["risk_level"] == "moderate"

    predictions = _rows(session_factory, MLPrediction)
    assert len(predictions) == 1
    record = predictions[0]
    assert record.predicted_class == "afib"
    assert record.afib_detected is True
    assert record.pvc_count == 2
    assert record.pac_count is None
    assert record.ambiguous_beat_count == 0
    assert record.pipeline_version == "ecg-multimodel-1.0.0"
    assert record.quality_status == "good"
    assert record.usable_percentage == 100.0


def test_analysis_is_refused_while_the_session_is_active(
    scoped_client, known_session, session_factory
):
    _add_chunks(session_factory, status="active")

    response = scoped_client.post(
        f"/sessions/{known_session}/analysis", headers=_token()
    )

    assert response.status_code == 409
    assert response.json()["code"] == "session_active"


def test_live_analysis_does_not_persist(scoped_client, known_session, session_factory):
    _add_chunks(session_factory, status="active")

    response = scoped_client.get(
        f"/sessions/{known_session}/analysis/live", headers=_token()
    )

    assert response.status_code == 200
    body = response.json()
    assert body["analysis_version"] == 0
    # The live poll deliberately skips the five models and the advisor.
    assert body["abnormality"]["status"] == "unavailable"
    assert "live preview" in body["abnormality"]["reason"].lower()
    assert body["advice"]["available"] is False
    assert _rows(session_factory, AnalysisResult) == []
    assert _rows(session_factory, MLPrediction) == []


def test_analysis_without_chunks_is_unusable(scoped_client, known_session, session_factory):
    async def _complete():
        async with session_factory() as session:
            known = await session.get(KnownSession, SESSION_ID)
            known.status = "completed"
            await session.commit()

    asyncio.run(_complete())

    response = scoped_client.post(
        f"/sessions/{known_session}/analysis", headers=_token()
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "unusable"
    assert body["measurements"]["heart_rate_bpm"] is None
    assert body["signal"]["quality"]["reasons"]
    assert body["advice"]["case"] == "insufficient_quality"


def test_analysis_requires_a_user_token(scoped_client, known_session, session_factory):
    _add_chunks(session_factory)

    assert scoped_client.post(f"/sessions/{known_session}/analysis").status_code == 401


def test_analysis_is_404_for_an_unknown_session(scoped_client, unregistered_session_id):
    response = scoped_client.post(
        f"/sessions/{unregistered_session_id}/analysis", headers=_token()
    )

    assert response.status_code == 404


@pytest.mark.parametrize("role", ["operator", "admin"])
def test_both_operator_roles_can_run_analysis(
    scoped_client, known_session, session_factory, role
):
    _add_chunks(session_factory, status="active")

    response = scoped_client.get(
        f"/sessions/{known_session}/analysis/live",
        headers=_token(role, 7),
    )
    assert response.status_code == 200


def test_ml_prediction_history_lists_stored_runs(
    scoped_client, known_session, session_factory
):
    _add_chunks(session_factory)

    created = scoped_client.post(
        f"/sessions/{known_session}/analysis", headers=_token()
    )
    assert created.status_code == 200

    history = scoped_client.get(
        f"/sessions/{known_session}/ml-predictions", headers=_token()
    )

    assert history.status_code == 200
    body = history.json()
    assert body["count"] == 1
    assert body["predictions"][0]["analysis_version"] == 1
    assert body["predictions"][0]["advisor_provider"] == "template"
    assert body["predictions"][0]["pipeline_version"] == "ecg-multimodel-1.0.0"


def test_summary_code_prefers_afib_and_keeps_norm_out_of_abnormality():
    from app.routes.analysis import _summary_code

    payload = {
        "abnormality": {"status": "negative", "classes": {}},
        "rhythm": {"status": "afib", "afib_probability": 0.8},
        "pvc": {"status": "negative"},
        "pac": {"status": "negative"},
    }
    assert _summary_code(payload)[0] == "afib"

    payload["rhythm"] = {"status": "non_af"}
    payload["abnormality"] = {"status": "negative", "normal_pattern": True, "classes": {}}
    assert _summary_code(payload)[0] == "normal"

    payload["abnormality"] = {
        "status": "positive",
        "positive_categories": ["CD"],
        "classes": {"CD": {"probability": 0.85}},
    }
    code, label, probability = _summary_code(payload)
    assert code == "abnormality"
    assert "CD" in label
    assert probability == pytest.approx(0.85)


def test_quality_gate_cannot_be_disabled_for_a_device_recording(
    scoped_client, known_session, session_factory
):
    _add_chunks(session_factory)

    response = scoped_client.post(
        f"/sessions/{known_session}/analysis",
        json={"apply_quality_gate": False},
        headers=_token(),
    )

    assert response.status_code == 422
    assert response.json()["code"] == "quality_gate_required"
    # No analysis row is created by a refused mode.
    assert _rows(session_factory, AnalysisResult) == []


def test_research_mode_is_allowed_for_a_csv_simulation_and_compares_modes(
    scoped_client, known_session, session_factory
):
    from datetime import datetime, timezone

    _add_chunks(session_factory)

    async def _prepare():
        async with session_factory() as session:
            known = await session.get(KnownSession, SESSION_ID)
            session.add(
                SimulationRun(
                    session_id=SESSION_ID,
                    scenario="csv",
                    label="annotated.csv",
                    status="stopped",
                    started_at=datetime.now(timezone.utc),
                    chunks_sent=1,
                    readings_sent=0,
                )
            )
            session.add(
                AnalysisResult(
                    session_id=SESSION_ID,
                    version=1,
                    status="completed",
                    analysis={
                        "analysis_version": 1,
                        "analysis_mode": "clinical",
                        "status": "completed",
                        "signal": {
                            "quality": {
                                "gate_applied": True,
                                "usable_seconds": 6.0,
                                "unusable_seconds": 6.0,
                                "usable_percentage": 50.0,
                                "excluded_regions": [
                                    {"start_seconds": 6.0, "end_seconds": 12.0}
                                ],
                                "diagnostic_excluded_regions": [
                                    {"start_seconds": 6.0, "end_seconds": 12.0}
                                ],
                                "windows": [],
                            }
                        },
                        "rhythm": {"status": "non_af", "coverage_limited": True},
                        "abnormality": {"status": "negative"},
                        "pvc": {"status": "negative", "count": 0},
                        "pac": {"status": "negative", "count": 0},
                    },
                )
            )
            await session.commit()

    asyncio.run(_prepare())

    response = scoped_client.post(
        f"/sessions/{known_session}/analysis",
        json={"apply_quality_gate": False},
        headers=_token(),
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["analysis_mode"] == "research_ungated"
    assert payload["quality_gate_applied"] is False
    assert payload["quality_assessed"] is False
    assert payload["signal"]["quality"]["status"] == "not_assessed"
    assert payload["signal"]["quality"]["windows"] == []
    comparison = payload["comparison"]
    assert comparison["available"] is True
    assert comparison["current_mode"] == "research_ungated"
    assert comparison["previous_mode"] == "clinical"
    assert comparison["quality"]["clinical"]["usable_percentage"] == 50.0
