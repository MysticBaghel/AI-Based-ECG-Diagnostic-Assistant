"""The advisory packaging, template cases and the API-ready provider."""

from app.ai.advisory import DISCLAIMER, RemoteAdvisor, build_request, get_advisor
from app.ai.prompt import INPUT_SCHEMA_VERSION, PROMPT_VERSION, SYSTEM_PROMPT


def _analysis(
    *,
    afib=False,
    abnormal=False,
    pvc=0,
    pac=0,
    usable=True,
    unavailable=(),
    ambiguous=0,
    simulation=None,
    findings=None,
):
    def section(role, status, available=None, **extra):
        if role in unavailable:
            return {
                "status": "unavailable",
                "available": False,
                "reason": f"No {role} model.",
                **extra,
            }
        return {
            "status": status,
            "available": True if available is None else available,
            "reason": "",
            **extra,
        }

    return {
        "session_id": "33333333-3333-4333-8333-333333333333",
        "schema_version": "unified-analysis/v1",
        "pipeline_version": "ecg-multimodel-1.0.0",
        "signal": {
            "sample_rate_hz": 200,
            "sample_count": 2400,
            "duration_seconds": 12.0,
            "chunks": 1,
            "quality": {
                "status": "good" if usable else "unusable",
                "score": 86.0,
                "level": "good" if usable else "unusable",
                "usable": usable,
                "usable_seconds": 12.0 if usable else 0.0,
                "usable_percentage": 100.0 if usable else 0.0,
                "reasons": [] if usable else ["Signal is flat."],
            },
        },
        "measurements": {
            "heart_rate_bpm": 72.0,
            "heart_rate_min_bpm": 68.0,
            "heart_rate_max_bpm": 76.0,
            "rr_mean_ms": 833.0,
            "rr_std_ms": 18.0,
            "rmssd_ms": 22.0,
            "pnn50_percent": 6.0,
            "beats_detected": 15,
            "beats_analyzed": 13,
        },
        "abnormality": section(
            "abnormality",
            "positive" if abnormal else "negative",
            classes={
                "NORM": {"probability": 0.2, "threshold": 0.3298, "positive": False},
                "CD": {"probability": 0.9 if abnormal else 0.3, "threshold": 0.7943, "positive": abnormal},
            },
            positive_categories=["CD"] if abnormal else [],
            normal_pattern=not abnormal,
            model={"name": "PTBXL_LeadIII_ResNet1D", "version": "1.0.0"},
        ),
        "rhythm": section(
            "rhythm",
            "afib" if afib else "non_af",
            afib_detected=afib,
            afib_probability=0.91 if afib else 0.01,
            flagged_percentage_of_analyzed=100.0 if afib else 0.0,
        ),
        "pvc": section(
            "pvc",
            "positive" if pvc else "negative",
            count=pvc,
            burden_percent=round(pvc / 13 * 100, 2) if pvc else 0.0,
            analyzed_beats=13,
            beats=[],
        ),
        "pac": section(
            "pac",
            "positive" if pac else "negative",
            count=pac,
            burden_percent=round(pac / 13 * 100, 2) if pac else 0.0,
            analyzed_beats=13,
            beats=[],
        ),
        "beats": {"ambiguous": [{"beat_index": index} for index in range(ambiguous)]},
        "models": [
            {"role": "quality", "name": "ECG_Signal_Quality_CNN", "version": "1.0", "available": "quality" not in unavailable},
        ],
        "unavailable_models": [{"role": role, "reason": f"No {role} model."} for role in unavailable],
        "findings": findings or ["The rhythm model suggests atrial fibrillation."],
        "limitations": ["Screening aid only."],
        "simulation": simulation,
    }


def test_build_request_packages_sections_and_excludes_raw_samples():
    request = build_request(_analysis(afib=True, abnormal=True, pvc=3, ambiguous=1))

    assert request["schema_version"] == INPUT_SCHEMA_VERSION == "ecg-advisor-input/v2"
    assert request["prompt_version"] == PROMPT_VERSION
    assert request["recording"]["session_id"].startswith("3333")
    assert request["recording"]["quality"]["usable"] is True
    assert request["measurements"]["heart_rate_bpm"] == 72.0
    assert request["measurements"]["beats_analyzed"] == 13
    assert request["abnormality"]["positive_categories"] == ["CD"]
    assert request["abnormality"]["probabilities"]["CD"] == 0.9
    assert request["rhythm"]["afib_detected"] is True
    assert request["pvc"]["count"] == 3
    assert request["ambiguous_beats"] == 1
    assert "samples" not in request
    assert "waveform_samples" not in request
    assert request["safety"]["not_a_diagnosis"] is True


def test_demonstration_provenance_is_carried_into_the_request():
    request = build_request(
        _analysis(simulation={"kind": "scenario", "scenario": "normal_sinus", "label": "Normal sinus rhythm"})
    )

    assert request["recording"]["is_demonstration"] is True
    assert request["recording"]["demonstration"]["scenario"] == "normal_sinus"


def test_the_template_advisor_has_cautious_wording_for_every_case():
    from app.ai.advisory import TemplateAdvisor

    advisor = TemplateAdvisor()
    scenarios = [
        ("normal", _analysis(), "low"),
        ("afib", _analysis(afib=True), "moderate"),
        ("abnormality", _analysis(abnormal=True), "moderate"),
        ("afib_and_abnormality", _analysis(afib=True, abnormal=True), "moderate"),
        ("pvc", _analysis(pvc=2), "moderate"),
        ("pac", _analysis(pac=2), "low"),
        ("pvc_and_pac", _analysis(pvc=2, pac=1), "moderate"),
        ("insufficient_quality", _analysis(usable=False), "unknown"),
        ("unavailable", _analysis(unavailable=("abnormality", "rhythm", "pvc", "pac")), "unknown"),
        ("partial", _analysis(unavailable=("pac",)), "unknown"),
    ]

    for expected_case, analysis, risk in scenarios:
        advice = advisor.advise(build_request(analysis))
        assert advice["case"] == expected_case, advice
        assert advice["risk_level"] == risk
        assert advice["headline"]
        assert advice["recommendations"]
        assert advice["disclaimer"] == DISCLAIMER
        assert advice["red_flags"]


def test_missing_models_produce_unavailable_advice_not_normal():
    from app.ai.advisory import TemplateAdvisor

    advice = TemplateAdvisor().advise(
        build_request(_analysis(unavailable=("abnormality", "rhythm", "pvc", "pac")))
    )

    assert advice["case"] == "unavailable"
    assert "normal" not in advice["headline"].lower()
    assert any("normal result" in item for item in advice["recommendations"])


def test_unusable_signal_produces_insufficient_quality_advice():
    from app.ai.advisory import TemplateAdvisor

    advice = TemplateAdvisor().advise(build_request(_analysis(usable=False)))

    assert advice["case"] == "insufficient_quality"
    assert "Signal quality" in advice["headline"]
    assert any("Repeat the recording" in item for item in advice["recommendations"])


def test_the_system_prompt_is_a_versioned_safety_contract():
    assert PROMPT_VERSION == "ecg-advisor-v3"
    assert "You do not classify, measure or diagnose" in SYSTEM_PROMPT
    assert "abnormality" in SYSTEM_PROMPT
    assert "rhythm" in SYSTEM_PROMPT
    assert "unavailable" in SYSTEM_PROMPT
    assert "Never mention medication" in SYSTEM_PROMPT
    assert "Do NOT write disclaimers" in SYSTEM_PROMPT
    assert "Do NOT repeat numbers" in SYSTEM_PROMPT
    assert "Use only facts in the input" in SYSTEM_PROMPT


def test_remote_advisor_without_a_url_falls_back_to_template_wording():
    advisor = RemoteAdvisor(url=None, api_key=None, model=None)

    assert advisor.available is False
    assert "AI_ADVISOR_API_URL" in advisor.reason

    advice = advisor.advise(build_request(_analysis(afib=True)))

    assert advice["available"] is True
    assert advice["provider"] == "template"
    assert advice["case"] == "afib"
    assert "AI_ADVISOR_API_URL" in advice["fallback_reason"]


def test_remote_advisor_parses_an_openai_envelope(monkeypatch):
    advisor = RemoteAdvisor(
        url="https://example.invalid/v1/chat/completions",
        api_key="secret",
        model="test-model",
    )
    response = {
        "choices": [
            {
                "message": {
                    "content": (
                        "```json\n"
                        '{"risk_level":"moderate","headline":"Review advised",'
                        '"summary":"A cautious summary.","recommendations":["Review the ECG."],'
                        '"red_flags":["Chest pain."],"confidence_note":"Model confidence is moderate."}'
                        "\n```"
                    )
                }
            }
        ]
    }
    monkeypatch.setattr(advisor, "_post", lambda messages: response)

    advice = advisor.advise(build_request(_analysis(afib=True)))

    assert advice["available"] is True
    assert advice["provider"] == "api"
    assert advice["provider_model"] == "test-model"
    # Risk and red flags are decided in code, never by the model.
    assert advice["risk_level"] == "moderate"
    assert advice["headline"] == "Review advised"
    assert advice["recommendations"] == ["Review the ECG."]
    assert "Chest pain, pressure or tightness." in advice["red_flags"]


def test_remote_advisor_turns_a_bad_response_into_template_fallback(monkeypatch):
    advisor = RemoteAdvisor(
        url="https://example.invalid/v1/chat/completions",
        api_key=None,
        model=None,
    )
    monkeypatch.setattr(advisor, "_post", lambda messages: {"choices": []})

    advice = advisor.advise(build_request(_analysis()))

    assert advice["available"] is True
    assert advice["provider"] == "template"
    assert advice["case"] == "normal"
    assert advice["fallback_reason"]


def test_remote_advisor_never_calls_the_llm_for_an_unavailable_analysis(monkeypatch):
    advisor = RemoteAdvisor(
        url="https://example.invalid/v1/chat/completions",
        api_key="secret",
        model="test-model",
    )

    def _boom(messages):
        raise AssertionError("the LLM must not be called without a finding")

    monkeypatch.setattr(advisor, "_post", _boom)
    advice = advisor.advise(
        build_request(_analysis(unavailable=("abnormality", "rhythm", "pvc", "pac")))
    )

    assert advice["provider"] == "template"
    assert advice["case"] == "unavailable"


def test_switching_to_the_api_provider_without_a_url_is_safe(monkeypatch):
    import app.ai.advisory as module

    monkeypatch.setattr(module, "AI_ADVISOR_PROVIDER", "api")
    monkeypatch.setattr(module, "AI_ADVISOR_API_URL", None)
    monkeypatch.setattr(module, "AI_ADVISOR_API_KEY", None)
    monkeypatch.setattr(module, "AI_ADVISOR_MODEL", None)
    module.reset_advisor()

    try:
        advisor = module.get_advisor()
        assert advisor.provider == "api"
        assert advisor.available is False

        advice = advisor.advise(build_request(_analysis(afib=True)))
        assert advice["available"] is True
        assert advice["provider"] == "template"
        assert advice["case"] == "afib"
    finally:
        module.reset_advisor()
        get_advisor()
