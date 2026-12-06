"""Aggregator policy: Cases 1-8, burdens, and never using zero for missing."""

from __future__ import annotations

import pytest

import numpy as np

from app.ml.aggregate import (
    ALL_NEGATIVE_SENTENCE,
    _amplitude_calibration,
    _burden,
    _beat_status,
    _build_findings,
    _lead_status,
)


def _gate(usable=True, seconds=60.0, level="good", percentage=100.0):
    class Gate:
        pass

    gate = Gate()
    gate.usable = usable
    gate.level = level
    gate.usable_seconds = seconds
    gate.section = {"usable_percentage": percentage}
    gate.reasons = ["clean"]
    return gate


def test_burden_uses_analyzed_beats_not_samples():
    assert _burden(4, 100) == 4.0
    assert _burden(0, 100) == 0.0
    # No analyzed beats is missing data, not 0 %.
    assert _burden(0, 0) is None


def test_beat_status_distinguishes_unavailable_from_negative():
    assert _beat_status({"available": False}, 10, 0) == "unavailable"
    assert _beat_status({"available": True}, 0, 0) == "insufficient_data"
    assert _beat_status({"available": True}, 10, 0) == "negative"
    assert _beat_status({"available": True}, 10, 2) == "positive"


def test_all_negative_requires_every_section_to_have_run():
    assert (
        app_all_negative(
            {"status": "negative"},
            {"status": "non_af"},
            {"status": "negative"},
            {"status": "negative"},
        )
        is True
    )
    # An unavailable model is not a negative finding.
    assert (
        app_all_negative(
            {"status": "negative"},
            {"status": "unavailable"},
            {"status": "negative"},
            {"status": "negative"},
        )
        is False
    )
    assert (
        app_all_negative(
            {"status": "positive"},
            {"status": "non_af"},
            {"status": "negative"},
            {"status": "negative"},
        )
        is False
    )


def app_all_negative(*sections):
    from app.ml.aggregate import _all_negative

    return _all_negative(*sections)


def test_findings_use_the_required_all_negative_sentence():
    findings = _build_findings(
        gate=_gate(),
        measurements={"heart_rate_bpm": 72.0, "beats_analyzed": 10},
        abnormality={"status": "negative", "normal_pattern": False},
        rhythm={"status": "non_af"},
        pvc={"status": "negative", "count": 0, "burden_percent": 0.0, "analyzed_beats": 10},
        pac={"status": "negative", "count": 0, "burden_percent": 0.0, "analyzed_beats": 10},
        ambiguous=0,
        unavailable=[],
    )
    assert ALL_NEGATIVE_SENTENCE in findings
    joined = " ".join(findings)
    assert "does not mean the patient is healthy" in joined


def test_findings_keep_afib_and_abnormality_independent():
    findings = _build_findings(
        gate=_gate(),
        measurements={"heart_rate_bpm": 90.0, "beats_analyzed": 40},
        abnormality={
            "status": "positive",
            "positive_categories": ["CD", "HYP"],
            "classes": {},
        },
        rhythm={"status": "afib", "flagged_percentage_of_analyzed": 50.0},
        pvc={"status": "positive", "count": 3, "burden_percent": 7.5, "analyzed_beats": 40},
        pac={"status": "negative", "count": 0, "burden_percent": 0.0, "analyzed_beats": 40},
        ambiguous=1,
        unavailable=[],
    )
    joined = " ".join(findings)
    assert "CD, HYP" in joined
    assert "atrial fibrillation" in joined
    assert "3 suspected PVC" in joined
    assert "1 beat(s) were positive for both PVC and PAC" in joined
    assert ALL_NEGATIVE_SENTENCE not in findings


def test_findings_never_describe_norm_as_an_abnormality():
    findings = _build_findings(
        gate=_gate(),
        measurements={"heart_rate_bpm": 70.0, "beats_analyzed": 10},
        abnormality={"status": "negative", "normal_pattern": True},
        rhythm={"status": "non_af"},
        pvc={"status": "negative", "count": 0, "burden_percent": 0.0, "analyzed_beats": 10},
        pac={"status": "negative", "count": 0, "burden_percent": 0.0, "analyzed_beats": 10},
        ambiguous=0,
        unavailable=[],
    )
    joined = " ".join(findings)
    assert "normal morphology pattern (NORM)" in joined
    assert "does not exclude a rhythm abnormality" in joined


def test_unavailable_model_is_reported_as_such():
    findings = _build_findings(
        gate=_gate(),
        measurements={"heart_rate_bpm": 70.0, "beats_analyzed": 10},
        abnormality={"status": "unavailable", "reason": "file missing"},
        rhythm={"status": "unavailable", "reason": "file missing"},
        pvc={"status": "negative", "count": 0, "burden_percent": 0.0, "analyzed_beats": 10},
        pac={"status": "negative", "count": 0, "burden_percent": 0.0, "analyzed_beats": 10},
        ambiguous=0,
        unavailable=[{"role": "rhythm"}, {"role": "pvc"}],
    )
    joined = " ".join(findings)
    assert "Unavailable model(s): pvc, rhythm" in joined
    assert ALL_NEGATIVE_SENTENCE not in findings


def test_beat_row_uses_the_own_model_probability():
    from app.ml.aggregate import _beat_row

    beat = {
        "beat_index": 4,
        "sample": 1000,
        "seconds": 4.0,
        "timestamp": "2026-12-06T09:00:04+00:00",
        "pvc_probability": 0.91,
        "pvc_threshold": 0.628,
        "pac_probability": 0.71,
        "pac_threshold": 0.522,
        "classification": "ambiguous",
        "quality": "clean",
    }

    assert _beat_row(beat, "pvc")["probability"] == 0.91
    assert _beat_row(beat, "pvc")["threshold"] == 0.628
    assert _beat_row(beat, "pac")["probability"] == 0.71
    assert _beat_row(beat, "pac")["threshold"] == 0.522


def test_amplitude_calibration_detects_adc_counts():
    millivolts = np.array([-1.0, 0.0, 0.8, -0.4, 1.2, 0.1])
    assert _amplitude_calibration(millivolts)["calibrated"] is True
    assert _amplitude_calibration(millivolts)["units"] == "mV"

    adc_counts = np.array([0.0, 120.0, 480.0, 512.0, 900.0, 1023.0])
    result = _amplitude_calibration(adc_counts)
    assert result["calibrated"] is False
    assert "ADC" in result["reason"]

    assert _amplitude_calibration(None)["calibrated"] is False
    assert _amplitude_calibration(np.array([float("nan")]))["calibrated"] is False


def test_lead_is_verified_only_when_explicitly_declared():
    from app.ml.registry import ModelRegistry

    spec = ModelRegistry().get("ptbxl")
    assert _lead_status(None, spec) == "unknown"
    assert _lead_status({"kind": "csv"}, spec) == "unknown"
    assert _lead_status({"kind": "csv", "lead": "II"}, spec) == "unknown"
    assert _lead_status({"kind": "csv", "lead": "III"}, spec) == "verified"
