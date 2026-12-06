"""Gated vs ungated comparison payloads."""

from __future__ import annotations

from app.ml.comparison import analysis_mode, build_comparison


def _payload(mode: str, *, afib: bool, usable: float, window: tuple[float, float]) -> dict:
    return {
        "analysis_version": 1,
        "analysis_mode": mode,
        "status": "completed",
        "recording": {"duration_seconds": 120.0},
        "signal": {
            "quality": {
                "gate_applied": mode == "clinical",
                "status": "fair",
                "usable_seconds": usable,
                "unusable_seconds": 120.0 - usable,
                "usable_percentage": usable / 120.0 * 100,
                "excluded_regions": [
                    {"start_seconds": 70.0, "end_seconds": 120.0}
                ]
                if mode == "clinical"
                else [],
                "diagnostic_excluded_regions": [
                    {"start_seconds": 70.0, "end_seconds": 120.0}
                ],
                "windows": [
                    {"start_seconds": 0, "end_seconds": 10, "clean": True, "noise_score": 0.01},
                    {"start_seconds": 70, "end_seconds": 80, "clean": False, "noise_score": 0.99},
                ],
            }
        },
        "rhythm": {
            "status": "afib" if afib else "non_af",
            "afib_detected": afib,
            "afib_probability": 0.93 if afib else 0.02,
            "windows": [
                {
                    "start_seconds": window[0],
                    "end_seconds": window[1],
                    "afib_probability": 0.93 if afib else 0.02,
                    "positive": afib,
                }
            ],
            "coverage_percentage": usable / 120.0 * 100,
            "coverage_limited": not afib and usable < 96,
            "coverage_reason": "limited coverage" if not afib else "",
        },
        "abnormality": {"status": "negative", "positive_categories": []},
        "pvc": {"status": "negative", "count": 0, "analyzed_beats": 20},
        "pac": {"status": "negative", "count": 0, "analyzed_beats": 20},
        "beats": {"timeline": []},
    }


def test_old_payload_is_treated_as_clinical():
    assert analysis_mode({}) == "clinical"
    assert analysis_mode({"analysis_mode": "nonsense"}) == "clinical"


def test_comparison_requires_the_other_mode():
    current = _payload("research_ungated", afib=True, usable=120, window=(0, 30))
    result = build_comparison(current=current, previous=None)

    assert result["available"] is False
    assert "other analysis mode" in result["reason"]

    result = build_comparison(current=current, previous=current)
    assert result["available"] is False


def test_comparison_keeps_both_modes_separate():
    clinical = _payload("clinical", afib=False, usable=50, window=(0, 30))
    research = _payload("research_ungated", afib=True, usable=120, window=(70, 100))

    result = build_comparison(current=research, previous=clinical)

    assert result["available"] is True
    assert result["quality"]["clinical"]["gate_applied"] is True
    assert result["quality"]["research_ungated"]["gate_applied"] is False
    assert result["quality"]["clinical"]["excluded_seconds"] == 50.0
    assert result["quality"]["research_ungated"]["diagnostic_noisy_seconds"] == 50.0
    assert result["predictions"]["clinical"]["rhythm_status"] == "non_af"
    assert result["predictions"]["clinical"]["coverage_limited"] is True
    assert result["predictions"]["research_ungated"]["rhythm_status"] == "afib"


def test_comparison_evaluates_both_modes_against_the_same_annotations():
    clinical = _payload("clinical", afib=False, usable=50, window=(0, 30))
    research = _payload("research_ungated", afib=True, usable=120, window=(70, 100))

    result = build_comparison(
        current=research,
        previous=clinical,
        annotation_text="start_seconds,end_seconds,label\n0,120,AFIB\n",
    )

    clinical_eval = result["recording_evaluation"]["clinical"]["models"]["afib"]
    research_eval = result["recording_evaluation"]["research_ungated"]["models"]["afib"]
    assert clinical_eval["available"] is True
    assert clinical_eval["matrix"] == [[0, 0], [1, 0]]  # missed AFib
    assert research_eval["matrix"] == [[0, 0], [0, 1]]  # detected AFib
