"""ECG sessions, analysis orchestration and the patient association."""

import pytest
from django.db import IntegrityError, transaction

from monitoring import telemetry
from monitoring.analysis import store_analysis
from monitoring.models import Session, SessionAnalysis

pytestmark = pytest.mark.django_db


def _start(client, patient, device):
    return client.post(
        "/api/sessions/",
        {"patient": patient.id, "device": str(device.id)},
        format="json",
    )


def _analysis_payload():
    return {
        "status": "completed",
        "signal": {
            "sample_rate_hz": 200,
            "sample_count": 1200,
            "duration_seconds": 6.0,
            "chunks": 3,
            "quality": {
                "score": 88.0,
                "level": "good",
                "usable": True,
                "reasons": ["No obvious quality problem detected."],
                "flatline": False,
                "clipping": False,
                "missing_samples": 0,
            },
            "filtering_note": "0.5-40 Hz + notch",
        },
        "measurements": {
            "heart_rate_bpm": 72.0,
            "rr_intervals_ms": [830.0, 835.0, 828.0],
            "rr_mean_ms": 831.0,
            "rr_std_ms": 3.2,
            "rmssd_ms": 4.1,
            "pnn50_percent": 0.0,
            "beats_detected": 4,
            "r_peak_seconds": [0.2, 1.03, 1.86, 2.69],
        },
        "ml": {
            "available": False,
            "reason": "No trained ECG model is configured.",
            "model_name": None,
            "model_version": None,
            "model_sha256": None,
            "architecture": "ECGNet-1DCNN",
            "device": None,
            "classes": [],
            "class_labels": {},
            "predicted_class": None,
            "predicted_label": None,
            "confidence": None,
            "probabilities": None,
            "window_count": 0,
            "window_seconds": 30.0,
            "signal_duration_seconds": 6.0,
            "analyzed_at": None,
        },
        "advice": {
            "available": True,
            "reason": "",
            "provider": "template",
            "provider_model": None,
            "prompt_version": "ecg-advisor-v1",
            "generated_at": "2026-10-28T10:00:00Z",
            "case": "unavailable",
            "risk_level": "unknown",
            "headline": "Automated classification unavailable",
            "summary": "No machine-learning class is available for this recording.",
            "recommendations": ["Repeat the recording if appropriate."],
            "red_flags": [],
            "confidence_note": "No class has been fabricated.",
            "disclaimer": "Automated screening aid, not a medical diagnosis.",
            "input": {},
        },
        "limitations": ["Screening aid only."],
        "findings": ["Measured heart rate: 72 bpm."],
        "analyzed_at": "2026-10-28T10:00:00Z",
    }


def test_operator_starts_and_stops_a_session(client_for, operator, patient_a, device_a):
    client = client_for(operator)

    started = _start(client, patient_a, device_a)
    assert started.status_code == 201
    assert started.data["status"] == "active"
    assert started.data["patient"] == patient_a.id
    assert started.data["patient_code"] == patient_a.patient_id
    assert started.data["patient_name"] == patient_a.full_name
    assert started.data["started_by"] == operator.id

    stopped = client.post(f"/api/sessions/{started.data['id']}/stop/")
    assert stopped.status_code == 200
    assert stopped.data["status"] == "completed"
    assert stopped.data["end_time"] is not None


def test_a_patient_can_have_multiple_sessions(
    client_for, operator, patient_a, device_a, device_b
):
    client = client_for(operator)

    first = _start(client, patient_a, device_a)
    client.post(f"/api/sessions/{first.data['id']}/stop/")
    second = _start(client, patient_a, device_b)

    assert first.status_code == 201
    assert second.status_code == 201
    assert Session.objects.filter(patient=patient_a).count() == 2
    assert all(
        row["patient_code"] == patient_a.patient_id
        for row in client.get("/api/sessions/").data
    )


def test_second_active_session_on_one_device_is_refused(
    client_for, operator, patient_a, device_a
):
    client = client_for(operator)

    assert _start(client, patient_a, device_a).status_code == 201
    second = _start(client, patient_a, device_a)
    assert second.status_code == 400
    assert "device" in second.data


def test_database_still_enforces_one_active_session(operator, patient_a, device_a):
    Session.objects.create(patient=patient_a, device=device_a, started_by=operator)

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Session.objects.create(
                patient=patient_a, device=device_a, started_by=operator
            )


def test_disabled_device_is_refused(client_for, operator, patient_a, disabled_device):
    response = _start(client_for(operator), patient_a, disabled_device)

    assert response.status_code == 400
    assert "device" in response.data


def test_device_dedicated_to_another_patient_is_refused(
    client_for, operator, patient_a, patient_b, device_a
):
    device_a.assigned_patient = patient_b
    device_a.save(update_fields=["assigned_patient"])

    response = _start(client_for(operator), patient_a, device_a)

    assert response.status_code == 400
    assert "dedicated" in response.data["device"][0]


def test_session_list_can_be_filtered_by_patient(
    client_for, operator, patient_a, patient_b, device_a, device_b
):
    client = client_for(operator)
    _start(client, patient_a, device_a)
    _start(client, patient_b, device_b)

    response = client.get(f"/api/sessions/?patient={patient_a.id}")

    assert len(response.data) == 1
    assert response.data[0]["patient"] == patient_a.id


def test_analysis_is_refused_while_the_session_is_active(
    client_for, operator, patient_a, device_a
):
    client = client_for(operator)
    started = _start(client, patient_a, device_a)

    response = client.post(f"/api/sessions/{started.data['id']}/analyze/")

    assert response.status_code == 400
    assert "Stop the recording" in response.data["detail"]


def test_analysis_runs_and_is_stored(
    client_for, operator, patient_a, device_a, monkeypatch
):
    client = client_for(operator)
    started = _start(client, patient_a, device_a)
    client.post(f"/api/sessions/{started.data['id']}/stop/")

    monkeypatch.setattr(
        telemetry, "run_analysis", lambda session_id, **kwargs: _analysis_payload()
    )
    response = client.post(f"/api/sessions/{started.data['id']}/analyze/")

    assert response.status_code == 200
    assert response.data["status"] == "completed"
    assert response.data["result"]["measurements"]["heart_rate_bpm"] == 72.0

    stored = SessionAnalysis.objects.get(session_id=started.data["id"])
    assert stored.status == SessionAnalysis.Status.COMPLETED
    assert stored.result["signal"]["quality"]["usable"] is True

    detail = client.get(f"/api/sessions/{started.data['id']}/analysis/")
    assert detail.status_code == 200
    assert detail.data["status"] == "completed"


def test_analysis_marks_a_telemetry_failure_instead_of_inventing_a_result(
    client_for, operator, patient_a, device_a, monkeypatch
):
    client = client_for(operator)
    started = _start(client, patient_a, device_a)
    client.post(f"/api/sessions/{started.data['id']}/stop/")

    def boom(session_id, **kwargs):
        raise telemetry.TelemetryError("compute service down")

    monkeypatch.setattr(telemetry, "run_analysis", boom)
    response = client.post(f"/api/sessions/{started.data['id']}/analyze/")

    assert response.status_code == 200
    assert response.data["status"] == "failed"
    assert "compute service down" in response.data["error"]
    assert response.data["result"] == {}


def test_analyze_forwards_the_quality_gate_option(
    client_for, operator, patient_a, device_a, monkeypatch
):
    from monitoring import telemetry

    client = client_for(operator)
    started = _start(client, patient_a, device_a)
    client.post(f"/api/sessions/{started.data['id']}/stop/")

    calls = {}

    def fake(session_id, **kwargs):
        calls.update(kwargs)
        return {**_analysis_payload(), "analysis_mode": "research_ungated", "quality_assessed": False}

    monkeypatch.setattr(telemetry, "run_analysis", fake)
    response = client.post(
        f"/api/sessions/{started.data['id']}/analyze/",
        {"apply_quality_gate": False},
        format="json",
    )

    assert response.status_code == 200
    assert calls["apply_quality_gate"] is False


def test_analysis_404_before_it_runs(client_for, operator, patient_a, device_a):
    client = client_for(operator)
    started = _start(client, patient_a, device_a)
    client.post(f"/api/sessions/{started.data['id']}/stop/")

    response = client.get(f"/api/sessions/{started.data['id']}/analysis/")

    assert response.status_code == 404


# --- finalizing a simulated recording -------------------------------------


def _signed_finalize(client, session_id, payload, *, key=None):
    import hashlib
    import hmac
    import json

    from django.conf import settings

    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    signature = hmac.new(
        (key or settings.JWT_SIGNING_KEY).encode(), body, hashlib.sha256
    ).hexdigest()
    return client.post(
        f"/api/internal/sessions/{session_id}/finalize/",
        data=body,
        content_type="application/json",
        HTTP_X_TELEMETRY_SIGNATURE=signature,
    )


def test_internal_finalize_persists_status_time_duration_and_rate(
    client, operator, patient_a, device_a
):
    from datetime import timedelta

    from django.utils import timezone

    started = timezone.now() - timedelta(minutes=2)
    session = Session.objects.create(
        patient=patient_a,
        device=device_a,
        started_by=operator,
        start_time=started,
    )
    ended = started + timedelta(seconds=60)

    response = _signed_finalize(
        client,
        session.id,
        {
            "status": "completed",
            "end_time": ended.isoformat(),
            "duration_seconds": 60.0,
            "sample_rate_hz": 250,
            "chunks_sent": 60,
        },
    )

    assert response.status_code == 200, response.content
    session.refresh_from_db()
    assert session.status == Session.Status.COMPLETED
    assert session.end_time is not None
    assert session.recorded_duration_seconds == 60.0
    assert session.sample_rate_hz == 250
    assert session.duration_seconds == 60.0


def test_internal_finalize_is_idempotent_and_rejects_a_bad_signature(
    client, operator, patient_a, device_a
):
    from django.utils import timezone

    session = Session.objects.create(
        patient=patient_a,
        device=device_a,
        started_by=operator,
    )

    bad = _signed_finalize(
        client,
        session.id,
        {"status": "completed", "duration_seconds": 5, "sample_rate_hz": 200},
        key="wrong-key",
    )
    assert bad.status_code == 403

    first = _signed_finalize(
        client,
        session.id,
        {
            "status": "completed",
            "end_time": timezone.now().isoformat(),
            "duration_seconds": 5.0,
            "sample_rate_hz": 200,
        },
    )
    assert first.status_code == 200
    session.refresh_from_db()
    first_end = session.end_time

    second = _signed_finalize(
        client,
        session.id,
        {
            "status": "completed",
            "end_time": (timezone.now()).isoformat(),
            "duration_seconds": 9.0,
            "sample_rate_hz": 250,
        },
    )
    assert second.status_code == 200
    session.refresh_from_db()
    # A completed row is not reopened or moved by a late callback.
    assert session.status == Session.Status.COMPLETED
    assert session.end_time == first_end
    assert session.recorded_duration_seconds == 5.0
    # Missing facts can still be repaired.
    assert session.sample_rate_hz == 200


def test_stop_persists_the_actual_rate_and_signal_duration(
    client_for, operator, patient_a, device_a, monkeypatch
):
    from datetime import timedelta

    from django.utils import timezone

    from monitoring import telemetry

    client = client_for(operator)
    started = _start(client, patient_a, device_a)
    assert started.status_code == 201
    session = Session.objects.get(id=started.data["id"])

    monkeypatch.setattr(
        telemetry,
        "fetch_session_summary",
        lambda session_id: {
            "session_id": str(session.id),
            "sample_rate_hz": 250,
            "sample_count": 15000,
            "chunk_count": 60,
            "duration_seconds": 60.0,
            "last_sample_time": (session.start_time + timedelta(seconds=60)).isoformat(),
        },
    )

    stopped = client.post(f"/api/sessions/{session.id}/stop/")
    assert stopped.status_code == 200
    session.refresh_from_db()
    assert session.status == Session.Status.COMPLETED
    assert session.sample_rate_hz == 250
    assert session.recorded_duration_seconds == 60.0
    assert stopped.data["duration_seconds"] == 60.0

    again = client.post(f"/api/sessions/{session.id}/stop/")
    assert again.status_code == 200
    assert again.data["status"] == "completed"


# --- unified five-model payload -------------------------------------------


def _unified_payload(status: str = "completed") -> dict:
    """A compact ``unified-analysis/v1`` payload with the sections the new
    pipeline produces. The legacy ``ml`` block stays present so the fallback
    path can still be exercised."""
    payload = _analysis_payload()
    payload.update(
        {
            "schema_version": "unified-analysis/v1",
            "pipeline_version": "ecg-multimodel-1.0.0",
            "status": status,
            "recording": {
                "input_source": "device",
                "duration_seconds": 60.0,
                "sample_rate_hz": 250,
                "sample_count": 15000,
                "chunks": 12,
                "analyzed_seconds": 60.0,
                "usable_seconds": 60.0,
                "unusable_seconds": 0.0,
                "usable_percentage": 100.0,
            },
            "abnormality": {
                "status": "negative",
                "available": True,
                "reason": "",
                "classes": {
                    "NORM": {
                        "probability": 0.84,
                        "threshold": 0.3298,
                        "positive": True,
                        "windows_positive": 6,
                        "windows_total": 6,
                    }
                },
                "positive_categories": [],
                "normal_pattern": True,
                "lead": "III",
                "lead_warning": "Trained on PTB-XL lead III.",
            },
            "rhythm": {
                "status": "non_af",
                "available": True,
                "reason": "",
                "afib_detected": False,
                "afib_probability": 0.02,
                "regions": [],
                "flagged_seconds": 0.0,
                "flagged_percentage_of_analyzed": 0.0,
            },
            "pvc": {
                "status": "negative",
                "available": True,
                "reason": "",
                "count": 0,
                "burden_percent": 0.0,
                "analyzed_beats": 4,
                "beats": [],
                "ambiguous_beats": 0,
            },
            "pac": {
                "status": "negative",
                "available": True,
                "reason": "",
                "count": 0,
                "burden_percent": 0.0,
                "analyzed_beats": 4,
                "beats": [],
                "ambiguous_beats": 0,
            },
            "beats": {
                "timeline": [],
                "ambiguous": [],
                "analyzed_beats": 4,
                "detected_beats": 4,
            },
            "models": [],
            "unavailable_models": [],
            "conflicts": [],
            "quality_limitations": [],
            "warnings": [],
            "findings": ["Measured heart rate: 72 bpm from 4 validated beats."],
        }
    )
    return payload


def _completed_session(operator, patient, device) -> Session:
    return Session.objects.create(
        patient=patient,
        device=device,
        started_by=operator,
        status=Session.Status.COMPLETED,
    )


@pytest.mark.parametrize(
    ("remote_status", "expected"),
    [
        ("completed", SessionAnalysis.Status.COMPLETED),
        ("partial", SessionAnalysis.Status.PARTIAL),
        ("insufficient_quality", SessionAnalysis.Status.INSUFFICIENT_QUALITY),
        ("unusable", SessionAnalysis.Status.UNUSABLE),
        ("unavailable", SessionAnalysis.Status.UNAVAILABLE),
        ("failed", SessionAnalysis.Status.FAILED),
    ],
)
def test_store_analysis_maps_the_unified_status(
    operator, patient_a, device_a, remote_status, expected
):
    session = _completed_session(operator, patient_a, device_a)

    analysis = store_analysis(session, _unified_payload(remote_status))

    assert analysis.status == expected
    assert SessionAnalysis.objects.get(session=session).status == expected


def test_insufficient_quality_is_not_downgraded_to_unusable(
    operator, patient_a, device_a
):
    """The explicit pipeline status wins over the legacy ``usable`` fallback."""
    session = _completed_session(operator, patient_a, device_a)
    payload = _unified_payload("insufficient_quality")
    payload["signal"]["quality"]["usable"] = False

    analysis = store_analysis(session, payload)

    assert analysis.status == SessionAnalysis.Status.INSUFFICIENT_QUALITY


def test_legacy_unusable_quality_still_maps_to_unusable(
    operator, patient_a, device_a
):
    session = _completed_session(operator, patient_a, device_a)
    payload = _analysis_payload()
    payload["signal"]["quality"]["usable"] = False

    analysis = store_analysis(session, payload)

    assert analysis.status == SessionAnalysis.Status.UNUSABLE


def test_store_analysis_prefers_the_pipeline_version(
    operator, patient_a, device_a
):
    session = _completed_session(operator, patient_a, device_a)
    payload = _unified_payload()
    payload["pipeline_version"] = "ecg-multimodel-9.9.9"

    analysis = store_analysis(session, payload)

    assert analysis.model_version == "ecg-multimodel-9.9.9"


def test_store_analysis_falls_back_to_the_legacy_model_version(
    operator, patient_a, device_a
):
    session = _completed_session(operator, patient_a, device_a)
    payload = _analysis_payload()
    payload["ml"]["model_version"] = "0.1.0"

    analysis = store_analysis(session, payload)

    assert analysis.model_version == "0.1.0"


def test_model_version_is_bounded_to_the_column_length(
    operator, patient_a, device_a
):
    session = _completed_session(operator, patient_a, device_a)
    payload = _unified_payload()
    payload["pipeline_version"] = "v" * 150

    analysis = store_analysis(session, payload)

    assert len(analysis.model_version) == 100


def test_store_analysis_repairs_session_rate_and_duration(
    operator, patient_a, device_a
):
    session = _completed_session(operator, patient_a, device_a)
    assert session.sample_rate_hz is None
    assert session.recorded_duration_seconds is None

    store_analysis(session, _unified_payload())
    session.refresh_from_db()

    assert session.sample_rate_hz == 200
    assert session.recorded_duration_seconds == 6.0
