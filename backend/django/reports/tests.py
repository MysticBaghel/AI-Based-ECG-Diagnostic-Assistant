"""PDF report generation, versioning and authorized download."""

import pytest

from monitoring.models import Session, SessionAnalysis
from reports.models import Report
from reports.service import generate_report

pytestmark = pytest.mark.django_db


def _make_session(operator, patient, device, *, status=Session.Status.COMPLETED):
    return Session.objects.create(
        patient=patient,
        device=device,
        started_by=operator,
        status=status,
    )


def _analysis_result():
    return {
        "status": "completed",
        "signal": {
            "sample_rate_hz": 200,
            "sample_count": 800,
            "duration_seconds": 4.0,
            "chunks": 2,
            "quality": {
                "score": 82.0,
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
            "heart_rate_bpm": 68.0,
            "rr_intervals_ms": [880.0, 885.0, 882.0],
            "rr_mean_ms": 882.3,
            "rr_std_ms": 2.5,
            "rmssd_ms": 3.0,
            "pnn50_percent": 0.0,
            "beats_detected": 4,
            "r_peak_seconds": [0.2, 1.08, 1.96, 2.84],
        },
        "ml": {
            "available": True,
            "reason": "",
            "model_name": "demo-cnn",
            "model_version": "0.1.0",
            "model_sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
            "architecture": "ECGNet-1DCNN",
            "device": "cpu",
            "classes": ["N", "A", "O", "~"],
            "class_labels": {
                "N": "Normal rhythm",
                "A": "Atrial fibrillation pattern",
                "O": "Other rhythm",
                "~": "Noisy / unreadable",
            },
            "predicted_class": "N",
            "predicted_label": "Normal rhythm",
            "confidence": 0.82,
            "probabilities": {"N": 0.82, "A": 0.08, "O": 0.06, "~": 0.04},
            "window_count": 1,
            "window_seconds": 30.0,
            "signal_duration_seconds": 4.0,
            "analyzed_at": "2026-10-28T10:00:00Z",
        },
        "advice": {
            "available": True,
            "reason": "",
            "provider": "template",
            "provider_model": None,
            "prompt_version": "ecg-advisor-v1",
            "generated_at": "2026-10-28T10:00:00Z",
            "case": "N",
            "risk_level": "low",
            "headline": "Normal rhythm pattern suggested",
            "summary": "The experimental classifier found a normal rhythm pattern. This is a screening signal, not a diagnosis.",
            "recommendations": ["Correlate this result with the patient's symptoms."],
            "red_flags": ["Chest pain, pressure or tightness."],
            "confidence_note": "Model confidence is reported separately from clinical certainty.",
            "disclaimer": "Automated screening aid, not a medical diagnosis.",
            "input": {},
        },
        "limitations": ["Screening aid only."],
        "findings": ["Measured heart rate: 68 bpm."],
        "analyzed_at": "2026-10-28T10:00:00Z",
    }


@pytest.fixture
def analysed_session(operator, patient_a, device_a):
    session = _make_session(operator, patient_a, device_a)
    SessionAnalysis.objects.create(
        session=session,
        status=SessionAnalysis.Status.COMPLETED,
        result=_analysis_result(),
        model_version="",
    )
    return session


@pytest.fixture
def ecg_payload(analysed_session):
    from reports import service

    samples = [0.1, 0.2, 0.0, -0.3, 0.8, -0.2] * 100
    original = service.telemetry.fetch_session_ecg

    def fake(session_id):
        return {
            "session_id": str(session_id),
            "sample_rate_hz": 200,
            "sample_count": len(samples),
            "chunks": [
                {
                    "chunk_index": 0,
                    "start_time": "2026-10-28T10:00:00Z",
                    "sample_rate_hz": 200,
                    "samples": samples,
                }
            ],
        }

    service.telemetry.fetch_session_ecg = fake
    yield fake
    service.telemetry.fetch_session_ecg = original


def test_report_is_a_valid_pdf_and_is_idempotent(
    client_for, operator, analysed_session, ecg_payload
):
    client = client_for(operator)
    url = f"/api/sessions/{analysed_session.id}/report/"

    first = client.post(url, {}, format="json")
    assert first.status_code == 201
    report = Report.objects.get()
    assert bytes(report.pdf).startswith(b"%PDF-1.4")
    assert bytes(report.pdf).rstrip().endswith(b"%%EOF")
    assert report.file_size > 1000
    assert len(report.checksum) == 64
    assert report.analysis_snapshot["patient"]["patient_id"] == analysed_session.patient.patient_id
    assert report.analysis_snapshot["measurements"]["heart_rate_bpm"] == 68.0

    second = client.post(url, {}, format="json")
    assert second.status_code == 200
    assert Report.objects.count() == 1
    assert second.data["report_id"] == first.data["report_id"]


def test_regenerate_creates_a_new_version(
    client_for, operator, analysed_session, ecg_payload
):
    client = client_for(operator)
    url = f"/api/sessions/{analysed_session.id}/report/"

    client.post(url, {}, format="json")
    regenerated = client.post(url, {"regenerate": True}, format="json")

    assert regenerated.status_code == 201
    assert Report.objects.count() == 2
    versions = sorted(Report.objects.values_list("version", flat=True))
    assert versions == [1, 2]

    history = client.get(f"/api/sessions/{analysed_session.id}/reports/")
    assert history.status_code == 200
    assert len(history.data) == 2


def test_report_cannot_be_generated_for_an_active_session(
    client_for, operator, patient_a, device_a
):
    active = _make_session(operator, patient_a, device_a, status=Session.Status.ACTIVE)

    response = client_for(operator).post(
        f"/api/sessions/{active.id}/report/", {}, format="json"
    )

    assert response.status_code == 400


def test_report_download_is_authorized_and_returns_a_pdf(
    client_for, operator, analysed_session, ecg_payload
):
    client = client_for(operator)
    client.post(f"/api/sessions/{analysed_session.id}/report/", {}, format="json")
    report = Report.objects.get()

    response = client.get(f"/api/reports/{report.id}/download/")

    assert response.status_code == 200
    assert response["Content-Type"] == "application/pdf"
    assert "attachment" in response["Content-Disposition"]
    assert response.content.startswith(b"%PDF-1.4")


def test_report_download_requires_authentication(api_client, analysed_session, ecg_payload):
    report = generate_report(analysed_session, user=None)

    response = api_client.get(f"/api/reports/{report.id}/download/")

    assert response.status_code == 401


def test_generate_report_requires_stored_analysis(
    client_for, operator, patient_a, device_a, ecg_payload, monkeypatch
):
    session = _make_session(operator, patient_a, device_a)
    from reports import service

    from monitoring import analysis as analysis_module

    def boom(session_id):
        raise analysis_module.telemetry.TelemetryError("compute service down")

    monkeypatch.setattr(analysis_module.telemetry, "run_analysis", boom)

    response = client_for(operator).post(
        f"/api/sessions/{session.id}/report/", {}, format="json"
    )

    assert response.status_code == 400
    assert "Could not generate the report" in response.data["detail"]


def _unified_analysis_result() -> dict:
    """A compact ``unified-analysis/v1`` payload matching the FastAPI contract.

    It mirrors a complete unified-analysis payload closely enough to exercise every
    new PDF section while staying small and deterministic.
    """
    payload = _analysis_result()
    payload.pop("ml", None)
    payload.update(
        {
            "schema_version": "unified-analysis/v1",
            "pipeline_version": "ecg-multimodel-1.0.0",
            "status": "completed",
            "recording": {
                "input_source": "device",
                "duration_seconds": 4.0,
                "sample_rate_hz": 200,
                "sample_count": 800,
                "chunks": 2,
                "analyzed_seconds": 4.0,
                "usable_seconds": 3.0,
                "unusable_seconds": 1.0,
                "usable_percentage": 75.0,
            },
            "signal": {
                "sample_rate_hz": 200,
                "sample_count": 800,
                "duration_seconds": 4.0,
                "chunks": 2,
                "quality": {
                    "status": "fair",
                    "usable": True,
                    "score": 82.0,
                    "level": "fair",
                    "reasons": ["One quality window was excluded."],
                    "flatline": False,
                    "clipping": False,
                    "missing_samples": 0,
                    "usable_seconds": 3.0,
                    "unusable_seconds": 1.0,
                    "usable_percentage": 75.0,
                    "usable_regions": [{"start_seconds": 0.0, "end_seconds": 3.0}],
                    "excluded_regions": [
                        {
                            "start_seconds": 3.0,
                            "end_seconds": 4.0,
                            "reason": "noise_score 0.81 >= 0.5265",
                        }
                    ],
                    "windows": [],
                    "model": {
                        "id": "quality",
                        "name": "ECG_Signal_Quality_CNN",
                        "version": "1.0",
                        "available": True,
                        "reason": "",
                    },
                    "source": "model",
                },
                "filtering_note": "0.5-40 Hz + notch",
            },
            "measurements": {
                "heart_rate_bpm": 68.0,
                "heart_rate_min_bpm": 64.0,
                "heart_rate_max_bpm": 72.0,
                "rr_intervals_ms": [880.0, 885.0, 882.0],
                "rr_mean_ms": 882.3,
                "rr_std_ms": 2.5,
                "rmssd_ms": 3.0,
                "pnn50_percent": 0.0,
                "beats_detected": 4,
                "beats_analyzed": 4,
                "r_peak_seconds": [0.2, 1.08, 1.96, 2.84],
                "r_peak_samples": [40, 216, 392, 568],
                "source": "validated_beats",
            },
            "abnormality": {
                "status": "negative",
                "available": True,
                "reason": "",
                "model": {
                    "id": "ptbxl",
                    "role": "abnormality",
                    "name": "PTBXL_LeadIII_ResNet1D",
                    "version": "1.0.0",
                    "available": True,
                    "reason": "",
                },
                "classes": {
                    "NORM": {
                        "probability": 0.84,
                        "threshold": 0.3298,
                        "positive": True,
                        "windows_positive": 1,
                        "windows_total": 1,
                    },
                    "MI": {
                        "probability": 0.04,
                        "threshold": 0.6152,
                        "positive": False,
                        "windows_positive": 0,
                        "windows_total": 1,
                    },
                    "STTC": {
                        "probability": 0.18,
                        "threshold": 0.4955,
                        "positive": False,
                        "windows_positive": 0,
                        "windows_total": 1,
                    },
                    "CD": {
                        "probability": 0.31,
                        "threshold": 0.7943,
                        "positive": False,
                        "windows_positive": 0,
                        "windows_total": 1,
                    },
                    "HYP": {
                        "probability": 0.22,
                        "threshold": 0.7217,
                        "positive": False,
                        "windows_positive": 0,
                        "windows_total": 1,
                    },
                },
                "positive_categories": [],
                "normal_pattern": True,
                "windows": [],
                "lead": "III",
                "lead_warning": (
                    "This model was trained on PTB-XL lead III. Verify that the "
                    "AD8232 electrode placement matches the lead it was trained "
                    "on before interpreting a morphology finding."
                ),
            },
            "rhythm": {
                "status": "non_af",
                "available": True,
                "reason": "",
                "afib_detected": False,
                "afib_probability": 0.02,
                "model": {
                    "id": "rhythm",
                    "role": "rhythm",
                    "name": "ECG_Rhythm_Model_V2",
                    "version": "2.0",
                    "available": True,
                    "reason": "",
                },
                "windows": [],
                "regions": [],
                "flagged_seconds": 0.0,
                "flagged_percentage_of_analyzed": 0.0,
                "note": "NON_AF does not mean normal sinus rhythm.",
            },
            "pvc": {
                "status": "positive",
                "available": True,
                "reason": "",
                "model": {
                    "id": "pvc",
                    "role": "pvc",
                    "name": "ECG_PVC_Classifier",
                    "version": "1.0",
                    "available": True,
                    "reason": "",
                },
                "count": 1,
                "burden_percent": 25.0,
                "analyzed_beats": 4,
                "beats": [
                    {"beat_index": 1, "sample": 216, "seconds": 1.08, "probability": 0.91}
                ],
                "ambiguous_beats": 0,
            },
            "pac": {
                "status": "positive",
                "available": True,
                "reason": "",
                "model": {
                    "id": "pac",
                    "role": "pac",
                    "name": "ECG_PAC_Classifier_V2",
                    "version": "2.0",
                    "available": True,
                    "reason": "",
                },
                "count": 1,
                "burden_percent": 25.0,
                "analyzed_beats": 4,
                "beats": [
                    {"beat_index": 2, "sample": 392, "seconds": 1.96, "probability": 0.77}
                ],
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
            "findings": [
                "Measured heart rate: 68 bpm from 4 validated beats.",
                "The rhythm model did not detect atrial fibrillation.",
            ],
            "conflicts": [],
            "quality_limitations": ["The last second of the recording was excluded."],
            "warnings": [
                "PTBXL_LeadIII_ResNet1D: preprocessing was inferred from the exported config."
            ],
            "limitations": [
                "Screening aid only; single-lead ECG.",
                "Findings apply only to the regions that passed the quality gate.",
            ],
            "model_evaluation": {
                "available": True,
                "provenance": "Recovered from the model archives.",
                "models": {
                    "rhythm": {
                        "id": "rhythm",
                        "name": "ECG_Rhythm_Model_V2",
                        "version": "2.0",
                        "dataset": "MIT-BIH AFDB",
                        "evaluation_unit": "30 s rhythm windows",
                        "classes": ["NON_AF", "AFIB"],
                        "threshold": 0.06776470690965652,
                        "sample_count": 6086,
                        "confusion_matrix_available": True,
                        "confusion_matrix": [[3474, 105], [557, 1950]],
                        "metrics": {
                            "accuracy": 0.8912257640486362,
                            "sensitivity": 0.7778220981252493,
                            "specificity": 0.9706621961441744,
                            "auroc": 0.9782141158709232,
                            "average_precision": 0.9655784811407631,
                        },
                        "available_metrics": [
                            "accuracy",
                            "sensitivity",
                            "specificity",
                            "auroc",
                            "average_precision",
                        ],
                    },
                    "ptbxl": {
                        "id": "ptbxl",
                        "name": "PTBXL_LeadIII_ResNet1D",
                        "version": "1.0.0",
                        "dataset": "PTB-XL 1.0.3",
                        "evaluation_unit": "10 s labelled records",
                        "classes": ["NORM", "MI", "STTC", "CD", "HYP"],
                        "sample_count": None,
                        "confusion_matrix_available": False,
                        "confusion_matrix": None,
                        "unavailable_reason": "The PTB-XL archive did not export test predictions.",
                        "per_class": {
                            "NORM": {
                                "threshold": 0.32982173562049866,
                                "auroc": 0.8303088761149998,
                                "average_precision": 0.7738304323597085,
                                "sensitivity": 0.8483904465212876,
                                "specificity": 0.6502092050209205,
                            }
                        },
                        "metrics": {},
                    },
                },
            },
            "recording_evaluation": {
                "available": False,
                "reason": (
                    "Recording-specific evaluation unavailable - ground truth "
                    "annotations required."
                ),
                "models": {},
            },
        }
    )
    payload["simulation"] = None
    return payload


def _store_unified_analysis(session, payload: dict | None = None) -> SessionAnalysis:
    return SessionAnalysis.objects.create(
        session=session,
        status=SessionAnalysis.Status.COMPLETED,
        result=payload or _unified_analysis_result(),
        model_version="ecg-multimodel-1.0.0",
    )




def _pdf_text(report) -> str:
    return bytes(report.pdf).decode("latin-1")


def _page_count(report) -> int:
    return bytes(report.pdf).count(b"/Type /Page ")


def test_report_contains_medical_sections_and_values(
    operator, patient_a, device_a, ecg_payload
):
    session = _make_session(operator, patient_a, device_a)
    _store_unified_analysis(session)

    report = generate_report(session, user=None)
    text = _pdf_text(report)

    for title in (
        "Electrocardiogram Report",
        "PATIENT INFORMATION",
        "ECG MEASUREMENTS",
        "ECG WAVEFORM",
        "AUTOMATED FINDINGS",
        "IMPRESSION",
        "RECOMMENDATIONS",
    ):
        assert title in text
    assert "Physician signature" in text
    assert "Electronically generated" in text
    assert "not a medical diagnosis" in text
    assert report.report_id in text
    assert session.patient.full_name in text
    assert "68 bpm" in text
    assert "882 ms" in text
    assert "108 bpm" not in text  # no fabricated measurement
    assert "PR interval" not in text
    assert "QRS duration" not in text
    assert "QTc" not in text


def test_short_recording_is_one_page(
    operator, patient_a, device_a, ecg_payload
):
    session = _make_session(operator, patient_a, device_a)
    _store_unified_analysis(session)

    report = generate_report(session, user=None)
    assert _page_count(report) == 1


def test_medical_report_has_no_engineering_or_evaluation_content(
    operator, patient_a, device_a, ecg_payload
):
    session = _make_session(operator, patient_a, device_a)
    _store_unified_analysis(session)
    text = _pdf_text(generate_report(session, user=None))

    forbidden = (
        "Confusion matrix",
        "AUROC",
        "Average precision",
        "Precision",
        "Recall",
        "F1 score",
        "threshold",
        "Threshold",
        "PTBXL",
        "PTB-XL",
        "ECG_Rhythm_Model",
        "ECG_PVC_Classifier",
        "sha256",
        "pipeline",
        "preprocessing",
        "Model evaluation",
        "Gated vs ungated",
        "Ground truth",
        "probability",
        "artifact",
    )
    for word in forbidden:
        assert word not in text, word


def test_legacy_payload_is_rendered_as_a_medical_report_without_fabrication(
    analysed_session, ecg_payload
):
    report = generate_report(analysed_session, user=None)
    text = _pdf_text(report)

    assert "Electrocardiogram Report" in text
    assert "AUTOMATED FINDINGS" in text
    assert "Not assessed" in text
    assert "No abnormalities detected" not in text
    assert "ML classification" not in text
    assert "Normal rhythm" not in text
    assert _page_count(report) == 1


def test_unavailable_sections_are_reported_as_not_assessed(
    operator, patient_a, device_a, ecg_payload
):
    session = _make_session(operator, patient_a, device_a)
    payload = _unified_analysis_result()
    payload["abnormality"].update({"status": "unavailable", "available": False, "classes": {}})
    payload["rhythm"].update({"status": "unavailable", "available": False})
    payload["pvc"].update({"status": "unavailable", "available": False, "count": None})
    payload["pac"].update({"status": "unavailable", "available": False, "count": None})
    _store_unified_analysis(session, payload)

    text = _pdf_text(generate_report(session, user=None))

    assert text.count("Not assessed") >= 3
    assert "No abnormalities detected" not in text
    assert "normal ECG" not in text.lower()


def test_research_mode_is_identified_but_no_comparison_is_printed(
    operator, patient_a, device_a, ecg_payload
):
    session = _make_session(operator, patient_a, device_a)
    payload = _unified_analysis_result()
    payload["analysis_mode"] = "research_ungated"
    payload["quality_gate_applied"] = False
    payload["quality_assessed"] = False
    payload["signal"]["quality"].update(
        {
            "assessed": False,
            "status": "not_assessed",
            "level": "not_assessed",
            "score": None,
            "gate_applied": False,
            "windows": [],
            "excluded_regions": [],
            "diagnostic_excluded_regions": [],
            "diagnostic_usable_percentage": None,
        }
    )
    _store_unified_analysis(session, payload)

    text = _pdf_text(generate_report(session, user=None))

    assert "EXPERIMENTAL MODE" in text
    assert "SIGNAL QUALITY ASSESSMENT DISABLED" in text
    assert "NOT FOR CLINICAL INTERPRETATION" in text
    assert "Not assessed" in text
    assert "Analysis coverage" in text
    assert "41.7% clean" not in text
    assert "Poor" not in text
    assert "Gated vs ungated" not in text
    assert "Confusion" not in text


def test_simulated_recording_is_identified(operator, patient_a, device_a, ecg_payload):
    session = _make_session(operator, patient_a, device_a)
    payload = _unified_analysis_result()
    payload["simulation"] = {"kind": "csv", "label": "AFIB_250Hz.csv"}
    _store_unified_analysis(session, payload)

    text = _pdf_text(generate_report(session, user=None))

    assert "SIMULATED RECORDING" in text
    assert "NOT A PATIENT ECG" in text


def test_low_coverage_negative_afib_is_limited_not_normal(
    operator, patient_a, device_a, ecg_payload
):
    session = _make_session(operator, patient_a, device_a)
    payload = _unified_analysis_result()
    payload["rhythm"].update(
        {
            "status": "non_af",
            "afib_detected": False,
            "afib_probability": 0.003,
            "coverage_percentage": 41.7,
            "coverage_limited": True,
            "coverage_reason": "The rhythm model analysed 41.7% of the recording after quality gating.",
        }
    )
    payload["signal"]["quality"].update(
        {
            "usable_seconds": 50.0,
            "unusable_seconds": 70.0,
            "usable_percentage": 41.7,
        }
    )
    _store_unified_analysis(session, payload)

    text = _pdf_text(generate_report(session, user=None))

    assert "Inconclusive" in text
    assert "41.7%" in text
    assert "No atrial fibrillation pattern was detected" not in text


def test_ecg_strips_are_drawn_with_scales(
    operator, patient_a, device_a, ecg_payload
):
    session = _make_session(operator, patient_a, device_a)
    _store_unified_analysis(session)
    text = _pdf_text(generate_report(session, user=None))

    assert "ECG WAVEFORM" in text
    assert "Time 4.0 s / strip" in text or "Time 2.0 s / strip" in text
    assert "Display scale" in text
    assert "formal amplitude calibration is not verified" in text
    assert "Suspected PVC beat" not in text


def test_long_recording_adds_a_second_page_for_additional_strips_only(
    operator, patient_a, device_a, ecg_payload
):
    session = _make_session(operator, patient_a, device_a)
    payload = _unified_analysis_result()
    payload["recording"]["duration_seconds"] = 120.0
    payload["signal"]["duration_seconds"] = 120.0
    payload["signal"]["quality"]["usable_regions"] = [
        {"start_seconds": 0.0, "end_seconds": 120.0}
    ]
    payload["rhythm"]["regions"] = [
        {"start_seconds": 0.0, "end_seconds": 75.0}
    ]
    payload["rhythm"]["status"] = "afib"
    payload["rhythm"]["afib_detected"] = True
    payload["rhythm"]["flagged_seconds"] = 75.0
    payload["rhythm"]["flagged_percentage_of_analyzed"] = 62.5
    _store_unified_analysis(session, payload)

    report = generate_report(session, user=None)
    pages = bytes(report.pdf).count(b"/Type /Page ")
    text = _pdf_text(report)

    assert pages == 2
    assert "ADDITIONAL ECG STRIPS" in text
    assert "Page 2 of 2" in text
    assert "ECG MEASUREMENTS" in text


def test_old_experimental_payload_without_quality_flag_is_not_assessed(
    operator, patient_a, device_a, ecg_payload
):
    session = _make_session(operator, patient_a, device_a)
    payload = _unified_analysis_result()
    payload["analysis_mode"] = "research_ungated"
    payload["quality_gate_applied"] = False
    payload.pop("quality_assessed", None)
    payload["signal"]["quality"].update(
        {
            "status": "poor",
            "usable_percentage": 100.0,
            "diagnostic_usable_percentage": 41.7,
            "windows": [{"start_seconds": 0, "end_seconds": 10, "clean": False}],
        }
    )
    _store_unified_analysis(session, payload)

    text = _pdf_text(generate_report(session, user=None))

    assert "Not assessed" in text
    assert "41.7%" not in text
    assert "Poor" not in text
    assert "NOT FOR CLINICAL INTERPRETATION" in text


def test_report_is_refreshed_after_reanalysis(analysed_session, ecg_payload):
    first = generate_report(analysed_session)
    analysis = analysed_session.analysis
    analysis.result = {**analysis.result, "analysis_mode": "research_ungated", "quality_assessed": False}
    analysis.save()
    second = generate_report(analysed_session)
    assert second.version == first.version + 1
    assert second.analysis_snapshot["analysis_mode"] == "research_ungated"
    assert generate_report(analysed_session).pk == second.pk
