"""End-to-end pipeline against the real five artifacts.

Skipped on a clean checkout: run `python scripts/prepare_models.py` first.
These tests are the contract check for the integrator: real weights, synthetic
recordings with known rhythms, and the section-level rules from the brief.

The weights are the exported artifacts, not replacements. Nothing here asserts a
diagnostic accuracy figure; it asserts that the five models run together, that
the quality gate shapes the analysis, and that missing data is never rendered as
a normal result.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import ROOT_DIR

MODELS_DIR = ROOT_DIR / "ml" / "models"
pytestmark = pytest.mark.skipif(
    not (MODELS_DIR / "quality" / "quality_model.keras").exists(),
    reason="ml/models has not been prepared",
)


def _scenario_samples(key: str, seconds: int = 60, rate: int = 200) -> list[float]:
    from app.simulation.generator import ScenarioGenerator
    from app.simulation.scenarios import get_scenario

    generator = ScenarioGenerator(get_scenario(key), seed=11)
    samples: list[float] = []
    for second in range(seconds):
        samples.extend(generator.chunk(float(second), 1.0))
    assert len(samples) == seconds * rate
    return samples


def _chunks(samples: list[float], rate: int = 200, seconds_per_chunk: int = 5):
    start = datetime(2026, 12, 6, 9, 0, tzinfo=timezone.utc)
    size = rate * seconds_per_chunk
    chunks = []
    for index in range(0, len(samples), size):
        part = samples[index:index + size]
        if len(part) < rate:
            break
        chunks.append(
            {
                "chunk_index": len(chunks),
                "sample_rate_hz": rate,
                "start_time": start + timedelta(seconds=len(chunks) * seconds_per_chunk),
                "samples": part,
            }
        )
    return chunks


@pytest.fixture(scope="module")
def service():
    from app.inference import InferenceService
    from app.ml.registry import ModelRegistry

    return InferenceService(registry=ModelRegistry(root=MODELS_DIR))


def _run(monkeypatch, service, samples, **options):
    import app.analysis as analysis_module

    monkeypatch.setattr(analysis_module, "get_inference_service", lambda: service)
    return analysis_module.run_analysis("session-1", _chunks(samples), **options)


def test_afib_recording_is_flagged_and_kept_separate_from_morphology(monkeypatch, service):
    payload = _run(monkeypatch, service, _scenario_samples("atrial_fibrillation"))

    assert payload["status"] == "completed"
    assert payload["signal"]["quality"]["usable"] is True
    assert payload["signal"]["quality"]["source"] == "model"
    assert payload["rhythm"]["status"] == "afib"
    assert payload["rhythm"]["afib_detected"] is True
    assert payload["rhythm"]["windows"]
    assert payload["rhythm"]["flagged_seconds"] > 0
    # Both models produced a result; neither replaced the other.
    assert payload["abnormality"]["status"] in {"positive", "negative"}
    assert payload["pvc"]["status"] == "negative"
    assert payload["pvc"]["count"] == 0
    assert payload["beats"]["analyzed_beats"] > 0
    assert payload["advice"]["case"] in {"afib", "afib_and_abnormality"}

    # Timestamps map back to the recording's origin.
    beat = payload["beats"]["timeline"][1]
    assert beat["timestamp"].startswith("2026-12-06T09:00:")
    assert beat["seconds"] == pytest.approx(beat["sample"] / 250, abs=0.01)


def test_a_clean_normal_recording_reports_no_abnormality(monkeypatch, service):
    payload = _run(monkeypatch, service, _scenario_samples("normal_sinus"))

    assert payload["signal"]["quality"]["usable"] is True
    assert payload["rhythm"]["status"] == "non_af"
    assert payload["pvc"]["count"] == 0
    assert payload["pac"]["count"] == 0
    if payload["abnormality"]["status"] == "negative":
        assert any(
            "No abnormalities detected by the available models" in finding
            for finding in payload["findings"]
        )
    # Never a health claim: the disclaimer says the opposite.
    assert any(
        "does not mean the patient is healthy" in finding
        for finding in payload["findings"]
    )
    assert not any(
        finding.strip().lower().startswith("the patient is healthy")
        for finding in payload["findings"]
    )


def test_a_partially_noisy_recording_excludes_the_noisy_region(
    monkeypatch, service
):
    samples = _scenario_samples("normal_sinus", seconds=60)
    # 50 Hz powerline interference from 30 s to 50 s: the quality model is very
    # sensitive to this artifact, so at least one 10 s window must be excluded.
    for index in range(30 * 200, min(50 * 200, len(samples))):
        t = index / 200
        samples[index] += 0.35 * math.sin(2 * math.pi * 50 * t)

    payload = _run(monkeypatch, service, samples)

    quality = payload["signal"]["quality"]
    assert quality["excluded_regions"], "the noisy region was not excluded"
    excluded = quality["excluded_regions"][0]
    assert excluded["start_seconds"] >= 25.0
    assert quality["usable_seconds"] < 60.0
    # Analysis is limited to the remaining signal, not abandoned.
    assert payload["rhythm"]["windows"]
    for window in payload["rhythm"]["windows"]:
        assert not (
            window["start_seconds"] < excluded["end_seconds"]
            and window["end_seconds"] > excluded["start_seconds"]
        )


def test_a_short_recording_leaves_rhythm_insufficient_without_crashing(monkeypatch, service):
    payload = _run(monkeypatch, service, _scenario_samples("normal_sinus", seconds=12))

    assert payload["rhythm"]["status"] == "insufficient_data"
    assert "30" in payload["rhythm"]["reason"]
    # A 12 s recording still supports at least one 10 s morphology window.
    assert payload["abnormality"]["status"] in {"positive", "negative"}
    assert payload["status"] == "partial"


def test_one_missing_model_makes_the_analysis_partial(monkeypatch, tmp_path):
    from app.inference import InferenceService
    from app.ml.registry import ModelRegistry

    # Copy only four artifacts: PAC is "not deployed".
    for model_id in ("ptbxl", "rhythm", "pvc", "quality"):
        source = MODELS_DIR / model_id
        target = tmp_path / model_id
        target.mkdir()
        for item in source.iterdir():
            if item.suffix == ".keras":
                (target / item.name).write_bytes(item.read_bytes())
    (tmp_path / "pac").mkdir()

    service = InferenceService(registry=ModelRegistry(root=tmp_path))
    payload = _run(monkeypatch, service, _scenario_samples("normal_sinus", seconds=35))

    assert payload["status"] == "partial"
    assert payload["pac"]["status"] == "unavailable"
    assert payload["pac"]["count"] is None
    assert any(row["role"] == "pac" for row in payload["unavailable_models"])
    assert payload["pvc"]["status"] in {"negative", "positive"}
    assert any("PAC" in warning or "pac" in warning for warning in payload["findings"])


def test_flatline_is_unusable_and_never_reported_as_normal(monkeypatch, service):
    payload = _run(monkeypatch, service, [0.0] * (200 * 20))

    assert payload["status"] == "unusable"
    assert payload["signal"]["quality"]["usable"] is False
    assert payload["signal"]["quality"]["usable_regions"] == []
    assert payload["rhythm"]["status"] == "insufficient_data"
    assert payload["pvc"]["count"] is None
    assert not any(
        "No abnormalities detected by the available models" in finding
        for finding in payload["findings"]
    )


def test_mixed_sampling_rates_are_refused(monkeypatch, service):
    import app.analysis as analysis_module

    monkeypatch.setattr(analysis_module, "get_inference_service", lambda: service)
    chunks = _chunks(_scenario_samples("normal_sinus", seconds=12))
    chunks[-1] = dict(chunks[-1], sample_rate_hz=250)

    payload = analysis_module.run_analysis("session-1", chunks)

    assert payload["status"] == "unusable"
    assert payload["measurements"]["heart_rate_bpm"] is None
    assert payload["abnormality"]["status"] in {"insufficient_data", "unavailable"}


def test_a_pvc_recording_produces_a_burden(monkeypatch, service):
    payload = _run(monkeypatch, service, _scenario_samples("frequent_pvc"))

    assert payload["pvc"]["status"] in {"positive", "negative"}
    assert payload["pvc"]["count"] is not None
    assert payload["pvc"]["analyzed_beats"] > 0
    if payload["pvc"]["count"]:
        expected = round(
            payload["pvc"]["count"] / payload["pvc"]["analyzed_beats"] * 100, 2
        )
        assert payload["pvc"]["burden_percent"] == pytest.approx(expected)
        assert payload["pvc"]["beats"]
        assert payload["beats"]["timeline"]
        assert any(
            beat["classification"] == "pvc" for beat in payload["beats"]["timeline"]
        )


def test_payload_carries_verified_historical_model_evaluation(monkeypatch, service):
    payload = _run(monkeypatch, service, _scenario_samples("normal_sinus", seconds=35))

    evaluation = payload["model_evaluation"]
    assert evaluation["available"] is True
    rhythm = evaluation["models"]["rhythm"]
    assert rhythm["confusion_matrix_available"] is True
    assert rhythm["sample_count"] == 6086
    assert rhythm["confusion_matrix"] == [[3474, 105], [557, 1950]]
    assert "auroc" in rhythm["available_metrics"]
    # The PTB-XL archive did not export predictions, so counts stay unavailable.
    ptbxl = evaluation["models"]["ptbxl"]
    assert ptbxl["confusion_matrix_available"] is False
    assert ptbxl["confusion_matrix"] is None
    assert "unavailable_reason" in ptbxl

    # No annotation file was supplied for this recording.
    recording = payload["recording_evaluation"]
    assert recording["available"] is False
    assert "ground truth annotations required" in recording["reason"]


def test_unknown_lead_is_reported_for_morphology(monkeypatch, service):
    payload = _run(monkeypatch, service, _scenario_samples("normal_sinus", seconds=35))

    abnormality = payload["abnormality"]
    assert abnormality["lead_status"] == "unknown"
    assert abnormality["lead_verified"] is False
    assert abnormality["reliability"] == "limited_unverified_lead"
    assert any(
        "unverified lead-placement" in finding for finding in payload["findings"]
    )


def test_adc_scale_is_never_reported_as_a_normal_result(monkeypatch, service):
    # Simulator samples are millivolts. Multiplying them by 500 produces the
    # range of raw 10-bit AD8232 counts. The deterministic clip check must stop
    # this before any model sees it as millivolts.
    samples = [value * 500.0 for value in _scenario_samples("normal_sinus", seconds=35)]
    payload = _run(monkeypatch, service, samples)

    assert payload["signal"]["quality"]["usable"] is False
    assert payload["status"] == "unusable"
    assert any(
        "clipped" in reason.lower()
        for reason in payload["signal"]["quality"].get("reasons") or []
    )
    assert not any(
        "No abnormalities detected by the available models" in finding
        for finding in payload["findings"]
    )


def test_api_response_schema_preserves_new_evaluation_and_quality_fields(monkeypatch, service):
    from app.schemas import AnalysisResponse

    import uuid

    payload = _run(monkeypatch, service, _scenario_samples("normal_sinus", seconds=35))
    payload["session_id"] = str(uuid.uuid4())
    payload["analysis_version"] = 1
    payload["comparison"] = {
        "available": False,
        "current_mode": "clinical",
        "reason": "Run the other analysis mode once.",
    }
    response = AnalysisResponse(**payload)

    assert response.model_evaluation["available"] is True
    assert response.model_evaluation["models"]["rhythm"]["confusion_matrix"] == [
        [3474, 105],
        [557, 1950],
    ]
    assert response.recording_evaluation["available"] is False
    assert response.analysis_mode == "clinical"
    assert response.quality_gate_applied is True
    assert response.quality_assessed is True
    assert response.signal.quality.assessed is True
    assert response.comparison["available"] is False
    assert response.signal.quality.gate_applied is True
    assert response.signal.quality.diagnostic_usable_percentage is not None
    assert response.signal.quality.windows[0].noise_probability is not None
    # The lead is not declared by this simulator run.
    assert response.abnormality.lead_status == "unknown"
    assert response.abnormality.reliability == "limited_unverified_lead"
    assert any(
        model.threshold is not None or model.thresholds for model in response.models
    )


def test_ground_truth_annotations_reach_the_analysis_payload(monkeypatch, service):
    import app.analysis as analysis_module

    monkeypatch.setattr(analysis_module, "get_inference_service", lambda: service)
    samples = _scenario_samples("atrial_fibrillation", seconds=60)

    payload = analysis_module.run_analysis(
        "session-annotated",
        _chunks(samples),
        annotation_text="start_seconds,end_seconds,label\n0,60,AFIB\n",
    )

    evaluation = payload["recording_evaluation"]
    assert evaluation["available"] is True
    afib = evaluation["models"]["afib"]
    assert afib["available"] is True
    assert afib["sample_count"] == len(payload["rhythm"]["windows"])
    assert afib["matrix"] == [[0, 0], [0, afib["sample_count"]]]
    # The historical evaluation is still separate and untouched.
    assert payload["model_evaluation"]["models"]["rhythm"]["sample_count"] == 6086


def test_research_mode_runs_all_models_on_the_complete_recording(monkeypatch, service):
    samples = _scenario_samples("normal_sinus", seconds=60)
    for index in range(30 * 200, min(50 * 200, len(samples))):
        t = index / 200
        samples[index] += 0.35 * math.sin(2 * math.pi * 50 * t)

    gated = _run(monkeypatch, service, samples)
    ungated = _run(monkeypatch, service, samples, ignore_quality_gate=True)

    assert gated["analysis_mode"] == "clinical"
    assert gated["signal"]["quality"]["gate_applied"] is True
    assert gated["signal"]["quality"]["excluded_regions"]

    assert ungated["analysis_mode"] == "research_ungated"
    assert ungated["quality_gate_applied"] is False
    assert ungated["quality_assessed"] is False
    quality = ungated["signal"]["quality"]
    assert quality["gate_applied"] is False
    assert quality["assessed"] is False
    assert quality["status"] == "not_assessed"
    assert quality["score"] is None
    assert quality["source"] == "disabled"
    assert len(quality["usable_regions"]) == 1
    assert quality["usable_regions"][0]["start_seconds"] == 0.0
    assert quality["usable_regions"][0]["end_seconds"] == 60.0
    # No quality inference and no reused quality windows or intervals.
    assert quality["windows"] == []
    assert quality["diagnostic_excluded_regions"] == []
    assert quality["excluded_regions"] == []
    assert ungated["rhythm"]["windows"]
    assert any(
        window["start_seconds"] < 50
        for window in ungated["rhythm"]["windows"]
    )
    assert any(
        "Experimental mode — Signal Quality Assessment Disabled" in finding
        for finding in ungated["findings"]
    )


def test_low_coverage_afib_negative_is_a_limited_assessment(monkeypatch, service):
    samples = _scenario_samples("normal_sinus", seconds=120)
    # The quality model classifies 0-70 s as noisy. The remaining clean region is
    # long enough for the rhythm model but covers only 41.7% of the recording.
    for index in range(0, min(70 * 200, len(samples))):
        t = index / 200
        samples[index] += 0.35 * math.sin(2 * math.pi * 50 * t)

    payload = _run(monkeypatch, service, samples)

    assert payload["rhythm"]["status"] == "non_af"
    assert payload["rhythm"]["coverage_limited"] is True
    assert payload["rhythm"]["coverage_percentage"] < 80
    assert "limited assessment" in payload["rhythm"]["coverage_reason"]
    assert any(
        "limited assessment" in finding for finding in payload["findings"]
    )
    assert not any(
        "No abnormalities detected by the available models" in finding
        for finding in payload["findings"]
    )
