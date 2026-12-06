"""AI advisory pipeline: package the unified analysis, then produce short advice.

Where each part of the advice comes from:

* the five models and the DSP (``analysis["abnormality"]``, ``["rhythm"]``,
  ``["pvc"]``, ``["pac"]``, ``["measurements"]``): the findings. The advisor
  never re-derives them.
* code (deterministic): risk level, red flags, confidence note, disclaimer.
* provider (template or LLM): only the wording: headline, summary,
  recommendations.

Providers:

* ``template`` - hard-coded wording per case. No network, no key.
* ``api`` - OpenAI-compatible chat-completions call for the wording. Only used
  when the analysis produced a real finding. If the call fails, template wording
  is returned (with ``fallback_reason``) instead of "advice unavailable".
* ``disabled`` - stores an explicit "advisor unavailable" result.
"""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

from app.ai.prompt import INPUT_SCHEMA_VERSION, PROMPT_VERSION, build_messages
from app.core.config import (
    AI_ADVISOR_API_KEY,
    AI_ADVISOR_API_URL,
    AI_ADVISOR_MODEL,
    AI_ADVISOR_PROVIDER,
    AI_ADVISOR_TIMEOUT_SECONDS,
)

logger = logging.getLogger(__name__)

DISCLAIMER = (
    "Automated screening aid, not a medical diagnosis. A qualified clinician must "
    "interpret the recording in the patient's clinical context."
)

#: Urgent-care symptoms. Hard-coded on purpose: safety text must not vary
#: between runs or providers.
COMMON_RED_FLAGS = [
    "Chest pain, pressure or tightness.",
    "Fainting or near-fainting.",
    "Severe or sudden shortness of breath.",
    "Palpitations with dizziness, sweating or collapse.",
]

#: Triage urgency is decided here, never by the LLM.
CASE_RISK = {
    "normal": "low",
    "pac": "low",
    "pvc": "moderate",
    "pvc_and_pac": "moderate",
    "abnormality": "moderate",
    "afib": "moderate",
    "afib_and_abnormality": "moderate",
    "insufficient_quality": "unknown",
    "unavailable": "unknown",
    "partial": "unknown",
    "unknown": "unknown",
}

CONFIDENCE_NOTE = {
    "normal": "A negative screening result does not rule out intermittent or "
    "morphological disease.",
    "pac": "The PAC model has low sensitivity; a negative result does not prove "
    "that PACs are absent.",
    "pvc": "The PVC model was evaluated on MIT-BIH beats; burden is an estimate "
    "from the analysed beats only.",
    "pvc_and_pac": "Some beats were positive for both models and are reported as "
    "ambiguous, not as two separate findings.",
    "abnormality": "PTB-XL patterns are uncalibrated screening signals, not "
    "confirmed diagnoses.",
    "afib": "AFib wording comes from an experimental single-lead rhythm model, "
    "not a confirmed rhythm.",
    "afib_and_abnormality": "Rhythm and morphology findings come from separate "
    "models and are reported independently.",
    "insufficient_quality": "No cardiac finding is reported from an insufficient "
    "signal.",
    "unavailable": "No finding has been fabricated for this recording.",
    "partial": "Some models were unavailable; the findings only reflect the "
    "models that ran.",
    "unknown": "No finding has been fabricated for this recording.",
}

#: Cases where the LLM adds wording value.
CLASSIFIED = {
    "normal",
    "pac",
    "pvc",
    "pvc_and_pac",
    "abnormality",
    "afib",
    "afib_and_abnormality",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _number(value: Any, digits: int = 1) -> float | None:
    try:
        if value is None:
            return None
        return round(float(value), digits)
    except (TypeError, ValueError):
        return None


def _classes_of(abnormality: dict) -> dict[str, float]:
    rows = abnormality.get("classes") or {}
    out: dict[str, float] = {}
    for name, row in rows.items():
        if isinstance(row, dict):
            value = row.get("probability")
        else:
            value = row
        if value is not None:
            out[str(name)] = float(value)
    return out


def build_request(analysis: dict) -> dict:
    """Package one analysis into the stored advisor input.

    Raw waveform samples are excluded. No direct patient identifiers.
    """

    signal = analysis.get("signal") or {}
    quality = signal.get("quality") or {}
    measurements = analysis.get("measurements") or {}
    simulation = analysis.get("simulation")
    abnormality = analysis.get("abnormality") or {}
    rhythm = analysis.get("rhythm") or {}
    pvc = analysis.get("pvc") or {}
    pac = analysis.get("pac") or {}
    beats = analysis.get("beats") or {}
    models = analysis.get("models") or []

    recording = {
        "session_id": analysis.get("session_id"),
        "duration_seconds": _number(signal.get("duration_seconds"), 3),
        "sample_rate_hz": signal.get("sample_rate_hz"),
        "chunks": signal.get("chunks", 0),
        "quality": {
            "status": quality.get("status") or quality.get("level", "unknown"),
            "score": quality.get("score"),
            "level": quality.get("level", "unknown"),
            "usable": bool(quality.get("usable")),
            "usable_seconds": quality.get("usable_seconds"),
            "usable_percentage": quality.get("usable_percentage"),
            "reasons": list(quality.get("reasons") or []),
        },
        "is_demonstration": simulation is not None,
        "demonstration": (
            {
                "kind": simulation.get("kind"),
                "scenario": simulation.get("scenario"),
                "label": simulation.get("label"),
            }
            if simulation
            else None
        ),
    }

    return {
        "schema_version": INPUT_SCHEMA_VERSION,
        "analysis_schema_version": analysis.get("schema_version") or "",
        "prompt_version": PROMPT_VERSION,
        "generated_at": _now(),
        "recording": recording,
        "measurements": {
            "heart_rate_bpm": _number(measurements.get("heart_rate_bpm")),
            "heart_rate_min_bpm": _number(measurements.get("heart_rate_min_bpm")),
            "heart_rate_max_bpm": _number(measurements.get("heart_rate_max_bpm")),
            "rr_mean_ms": _number(measurements.get("rr_mean_ms")),
            "rr_std_ms": _number(measurements.get("rr_std_ms")),
            "rmssd_ms": _number(measurements.get("rmssd_ms")),
            "pnn50_percent": _number(measurements.get("pnn50_percent")),
            "beats_detected": measurements.get("beats_detected", 0),
            "beats_analyzed": measurements.get("beats_analyzed", 0),
        },
        "abnormality": {
            "status": abnormality.get("status"),
            "positive_categories": list(abnormality.get("positive_categories") or []),
            "probabilities": _classes_of(abnormality),
            "reason": abnormality.get("reason") or "",
        },
        "rhythm": {
            "status": rhythm.get("status"),
            "afib_detected": rhythm.get("afib_detected"),
            "afib_probability": _number(rhythm.get("afib_probability"), 4),
            "flagged_percentage": _number(
                rhythm.get("flagged_percentage_of_analyzed"), 1
            ),
            "reason": rhythm.get("reason") or "",
        },
        "pvc": {
            "status": pvc.get("status"),
            "count": pvc.get("count"),
            "burden_percent": _number(pvc.get("burden_percent"), 2),
            "analyzed_beats": pvc.get("analyzed_beats"),
            "reason": pvc.get("reason") or "",
        },
        "pac": {
            "status": pac.get("status"),
            "count": pac.get("count"),
            "burden_percent": _number(pac.get("burden_percent"), 2),
            "analyzed_beats": pac.get("analyzed_beats"),
            "reason": pac.get("reason") or "",
        },
        "ambiguous_beats": len(beats.get("ambiguous") or []),
        "models": [
            {
                "role": row.get("role"),
                "name": row.get("name"),
                "version": row.get("version"),
                "available": bool(row.get("available")),
                "reason": row.get("reason") or "",
            }
            for row in models
        ],
        "unavailable_models": list(analysis.get("unavailable_models") or []),
        "findings": list(analysis.get("findings") or []),
        "limitations": list(analysis.get("limitations") or []),
        "safety": {"not_a_diagnosis": True, "single_lead": True},
    }


def _sections_of(request: dict) -> dict[str, dict]:
    """New-contract sections, or a legacy ``classification`` fallback."""

    if any(key in request for key in ("abnormality", "rhythm", "pvc", "pac")):
        return {
            "abnormality": request.get("abnormality") or {},
            "rhythm": request.get("rhythm") or {},
            "pvc": request.get("pvc") or {},
            "pac": request.get("pac") or {},
        }
    classification = request.get("classification") or {}
    code = str(classification.get("predicted_class") or "")
    return {
        "abnormality": {
            "status": "positive" if code == "O" else "negative" if code == "N" else "unavailable",
        },
        "rhythm": {
            "status": "afib" if code == "A" else "non_af" if code == "N" else "unavailable",
        },
        "pvc": {"status": "unavailable"},
        "pac": {"status": "unavailable"},
    }


def _classified_case(request: dict) -> str:
    recording = request.get("recording") or {}
    quality = recording.get("quality") or {}
    sections = _sections_of(request)

    statuses = {
        role: str((sections[role] or {}).get("status") or "unavailable")
        for role in ("abnormality", "rhythm", "pvc", "pac")
    }
    all_unavailable = all(status == "unavailable" for status in statuses.values())

    if all_unavailable and not quality.get("usable"):
        return "insufficient_quality"
    if all_unavailable:
        return "unavailable"

    afib = statuses["rhythm"] == "afib"
    abnormality = statuses["abnormality"] == "positive"
    pvc = statuses["pvc"] == "positive"
    pac = statuses["pac"] == "positive"

    if afib and abnormality:
        return "afib_and_abnormality"
    if afib:
        return "afib"
    if abnormality:
        return "abnormality"
    if pvc and pac:
        return "pvc_and_pac"
    if pvc:
        return "pvc"
    if pac:
        return "pac"

    if not quality.get("usable"):
        return "insufficient_quality"

    negative = {"negative", "non_af"}
    if statuses["abnormality"] in negative | {"insufficient_data"} and statuses["rhythm"] in negative | {"insufficient_data"}:
        if not any(status in {"unavailable", "insufficient_data"} for status in statuses.values()):
            return "normal"
    return "partial"


def _result(
    request: dict,
    *,
    provider: str,
    provider_model: str | None,
    case: str,
    headline: str,
    summary: str,
    recommendations: list[str],
    **extra: Any,
) -> dict:
    """Assemble the stored advice. Safety-relevant fields come from code."""

    return {
        "available": True,
        "reason": "",
        "provider": provider,
        "provider_model": provider_model,
        "prompt_version": PROMPT_VERSION,
        "generated_at": _now(),
        "case": case,
        "risk_level": CASE_RISK.get(case, "unknown"),
        "headline": headline,
        "summary": summary,
        "recommendations": recommendations,
        "red_flags": list(COMMON_RED_FLAGS),
        "confidence_note": CONFIDENCE_NOTE.get(case, CONFIDENCE_NOTE["unknown"]),
        "disclaimer": DISCLAIMER,
        "is_demonstration": bool((request.get("recording") or {}).get("is_demonstration")),
        "input": request,
        **extra,
    }


def unavailable_advice(provider: str, reason: str, request: dict | None = None) -> dict:
    return {
        "available": False,
        "reason": reason,
        "provider": provider,
        "provider_model": None,
        "prompt_version": PROMPT_VERSION,
        "generated_at": _now(),
        "case": "unavailable",
        "risk_level": "unknown",
        "headline": "AI advice unavailable",
        "summary": reason,
        "recommendations": [],
        "red_flags": [],
        "confidence_note": "",
        "disclaimer": DISCLAIMER,
        "is_demonstration": False,
        "input": request or {},
    }


# headline, summary, recommendations per case. Short on purpose: numbers,
# disclaimer and "simulated" badge are shown elsewhere in the UI.
_PROFILES: dict[str, tuple[str, str, list[str]]] = {
    "normal": (
        "No abnormality pattern detected",
        "None of the available models found an abnormality in the analyzable "
        "segments. A single-lead screening cannot rule out disease.",
        [
            "Match this result to symptoms and history.",
            "Repeat the recording if symptoms occur.",
        ],
    ),
    "afib": (
        "Irregular rhythm pattern flagged",
        "The rhythm model suggests atrial fibrillation in part of the recording. "
        "It needs clinical review to confirm.",
        [
            "Arrange prompt clinical review and a 12-lead ECG.",
            "Ask about palpitations, breathlessness and fainting.",
            "Repeat the recording after the patient rests.",
        ],
    ),
    "abnormality": (
        "Cardiac abnormality pattern flagged",
        "The morphology model suggests a pattern in one or more diagnostic "
        "groups. These are patterns, not confirmed diagnoses.",
        [
            "Arrange clinical review with a 12-lead ECG.",
            "Correlate with symptoms, history and medication.",
        ],
    ),
    "afib_and_abnormality": (
        "Rhythm and morphology patterns flagged",
        "Both the rhythm and morphology models flagged patterns. They can "
        "coexist and are reported separately.",
        [
            "Arrange prompt clinical review and a 12-lead ECG.",
            "Assess symptoms and current medication.",
            "Repeat the recording after rest.",
        ],
    ),
    "pvc": (
        "Suspected ventricular beats",
        "The beat model suggests premature ventricular contractions; the burden "
        "estimate shows how often they occurred.",
        [
            "Arrange clinical review of the beat findings.",
            "Correlate with symptoms and medication history.",
        ],
    ),
    "pac": (
        "Suspected atrial premature beats",
        "The beat model suggests premature atrial contractions. Its sensitivity "
        "is low, so a negative result is not proof of absence.",
        [
            "Correlate with symptoms and history.",
            "Repeat the recording if symptoms persist.",
        ],
    ),
    "pvc_and_pac": (
        "Mixed premature beats flagged",
        "The beat models flagged both ventricular and atrial premature beats; "
        "some beats were ambiguous.",
        [
            "Arrange clinical review of the beat findings.",
            "Correlate with symptoms and medication history.",
        ],
    ),
    "insufficient_quality": (
        "Signal quality insufficient",
        "The recording did not contain enough clean signal for reliable "
        "analysis. No cardiac finding is reported.",
        [
            "Check electrode placement and cable movement.",
            "Repeat the recording.",
        ],
    ),
    "partial": (
        "Partial automated analysis",
        "One or more models were unavailable or lacked enough data, so only the "
        "remaining findings are reported.",
        [
            "Do not treat a missing model as a normal result.",
            "Repeat the recording if a full analysis is needed.",
        ],
    ),
    "unavailable": (
        "Automated analysis unavailable",
        "No model produced a result for this recording.",
        [
            "Do not interpret this as a normal result.",
            "Repeat the recording or check the ML service.",
        ],
    ),
}


class TemplateAdvisor:
    """Deterministic wording, one profile per case. No LLM."""

    provider = "template"

    @property
    def available(self) -> bool:
        return True

    @property
    def reason(self) -> str:
        return ""

    def advise(self, request: dict, **extra: Any) -> dict:
        case = _classified_case(request)

        if case in _PROFILES:
            headline, summary, recommendations = _PROFILES[case]
        else:
            headline = "Automated analysis incomplete"
            summary = "The analysis did not produce a finding that can be worded safely."
            recommendations = [
                "Do not treat a missing result as normal.",
                "Repeat the recording if appropriate.",
            ]

        return _result(
            request,
            provider=self.provider,
            provider_model=None,
            case=case,
            headline=headline,
            summary=summary,
            recommendations=list(recommendations),
            **extra,
        )


class DisabledAdvisor:
    """The advisor switch is explicitly off."""

    provider = "disabled"

    def __init__(self, reason: str) -> None:
        self._reason = reason

    @property
    def available(self) -> bool:
        return False

    @property
    def reason(self) -> str:
        return self._reason

    def advise(self, request: dict) -> dict:
        return unavailable_advice(self.provider, self._reason, request)


class RemoteAdvisor:
    """OpenAI-compatible chat-completions advisor (wording only).

    Configure with AI_ADVISOR_PROVIDER=api, AI_ADVISOR_API_URL, AI_ADVISOR_API_KEY
    and AI_ADVISOR_MODEL. The LLM is called only when the analysis produced a
    real finding (see ``CLASSIFIED``). Everything else uses template wording, and
    any network/parse failure falls back to the template instead of showing
    "advice unavailable".
    """

    provider = "api"

    def __init__(
        self,
        *,
        url: str | None,
        api_key: str | None,
        model: str | None,
        timeout: float = 30.0,
    ) -> None:
        self.url = (url or "").strip()
        self.api_key = (api_key or "").strip()
        self.model = (model or "").strip() or "gpt-4o-mini"
        self.timeout = max(1.0, float(timeout))
        self._template = TemplateAdvisor()

    @property
    def available(self) -> bool:
        return bool(self.url and self.api_key)

    @property
    def reason(self) -> str:
        if not self.url:
            return "AI_ADVISOR_API_URL is empty."
        if not self.api_key:
            return "AI_ADVISOR_API_KEY is empty."
        return ""

    def _post(self, messages: list[dict]) -> dict:
        body = json.dumps(
            {
                "model": self.model,
                "messages": messages,
                "temperature": 0.2,
                "max_tokens": 300,
                "response_format": {"type": "json_object"},
            }
        ).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        request = urllib.request.Request(
            self.url, data=body, headers=headers, method="POST"
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            raw = response.read()
        if not raw:
            raise ValueError("The AI advisor returned an empty response.")
        return json.loads(raw)

    @staticmethod
    def _extract_content(payload: dict) -> dict:
        """Accept an OpenAI envelope or a direct JSON object."""

        if isinstance(payload, dict) and payload.get("headline") and payload.get("summary"):
            return payload

        choices = payload.get("choices") if isinstance(payload, dict) else None
        if not choices:
            raise ValueError("The AI advisor response has no choices.")
        message = choices[0].get("message") or {}
        content = message.get("content")
        if isinstance(content, dict):
            return content
        if not isinstance(content, str) or not content.strip():
            raise ValueError("The AI advisor returned no text content.")

        text = content.strip()
        if text.startswith("```"):
            text = text.strip("`")
            if text.lower().startswith("json"):
                text = text[4:]
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise ValueError("The AI advisor response did not contain a JSON object.")
        return json.loads(text[start : end + 1])

    def _fallback(self, request: dict, reason: str) -> dict:
        logger.info("Advisor using template wording: %s", reason)
        return self._template.advise(request, fallback_reason=reason)

    def advise(self, request: dict) -> dict:
        case = _classified_case(request)

        if case not in CLASSIFIED:
            return self._fallback(request, "no wordable finding")
        if not self.available:
            return self._fallback(request, self.reason)

        started = time.monotonic()
        try:
            payload = self._post(build_messages(request, case))
            data = self._extract_content(payload)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            logger.warning("AI advisor HTTP %s: %s", exc.code, detail)
            return self._fallback(request, f"advisor service answered HTTP {exc.code}")
        except (urllib.error.URLError, OSError, ValueError, TypeError) as exc:
            logger.warning("AI advisor failed: %s", exc)
            return self._fallback(request, f"advisor service failed: {str(exc)[:200]}")

        headline = str(data.get("headline") or "").strip()[:90]
        summary = str(data.get("summary") or "").strip()[:400]
        recs = data.get("recommendations")
        if isinstance(recs, str):
            recs = [recs]
        if not isinstance(recs, list):
            recs = []
        recommendations = [
            str(item).strip()[:140] for item in recs if item is not None and str(item).strip()
        ][:3]

        if not headline or not summary or not recommendations:
            return self._fallback(request, "advisor returned an incomplete note")

        return _result(
            request,
            provider=self.provider,
            provider_model=self.model,
            case=case,
            headline=headline,
            summary=summary,
            recommendations=recommendations,
            latency_ms=int((time.monotonic() - started) * 1000),
        )


_advisor: Any | None = None


def get_advisor() -> TemplateAdvisor | RemoteAdvisor | DisabledAdvisor:
    """The configured advisor, created once per process."""

    global _advisor
    if _advisor is not None:
        return _advisor

    if AI_ADVISOR_PROVIDER == "template":
        _advisor = TemplateAdvisor()
    elif AI_ADVISOR_PROVIDER == "api":
        _advisor = RemoteAdvisor(
            url=AI_ADVISOR_API_URL,
            api_key=AI_ADVISOR_API_KEY,
            model=AI_ADVISOR_MODEL,
            timeout=AI_ADVISOR_TIMEOUT_SECONDS,
        )
    else:
        _advisor = DisabledAdvisor(
            "The AI advisory layer is disabled on this deployment (AI_ADVISOR_PROVIDER=disabled)."
        )
    return _advisor


def reset_advisor() -> None:
    """Testing hook: rebuild the advisor from the current configuration."""

    global _advisor
    _advisor = None


def advise(analysis: dict) -> dict:
    """Package ``analysis`` and run the configured advisor."""

    request = build_request(analysis)
    advisor = get_advisor()
    try:
        return advisor.advise(request)
    except Exception as exc:  # noqa: BLE001 - advice must never break analysis
        logger.exception("Advisor crashed")
        return unavailable_advice(
            getattr(advisor, "provider", "unknown"),
            f"The advisory layer failed: {str(exc)[:300]}",
            request,
        )


__all__ = [
    "DISCLAIMER",
    "DisabledAdvisor",
    "RemoteAdvisor",
    "TemplateAdvisor",
    "advise",
    "build_request",
    "unavailable_advice",
    "get_advisor",
    "reset_advisor",
]
