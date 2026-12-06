# AI advisory pipeline

The advice shown on the analysis page is produced by a small, provider-neutral
pipeline. It is separate from the five ECG models: the quality gate and the
models produce findings, the advisory layer turns those findings into cautious
wording. Today the wording is deterministic per case; an external AI API can
replace it without changing storage or the UI.

## Pieces

| File | Role |
| --- | --- |
| `app/ai/prompt.py` | Versioned system prompt (`PROMPT_VERSION = "ecg-advisor-v3"`) and the input contract (`ecg-advisor-input/v2`). |
| `app/ai/advisory.py` | Packages the analysis (`build_request`), classifies it into one case, defines `TemplateAdvisor` (default), `RemoteAdvisor` (OpenAI-compatible) and `DisabledAdvisor`. |
| `app/analysis.py` | Runs the advisor after the five-model pipeline and writes `advice` into the stored analysis. |
| `app/routes/analysis.py` | Persists the analysis and the `ml_predictions` audit row; exposes the history endpoint. |

## Packaged request (`advice.input`)

```json
{
  "schema_version": "ecg-advisor-input/v2",
  "prompt_version": "ecg-advisor-v3",
  "recording": {
    "session_id": "…",
    "duration_seconds": 61.2,
    "sample_rate_hz": 250,
    "quality": {"status": "good", "usable": true, "usable_seconds": 60.0,
                "usable_percentage": 100.0, "reasons": []},
    "is_demonstration": false,
    "demonstration": null
  },
  "measurements": {"heart_rate_bpm": 72.0, "heart_rate_min_bpm": 68.0,
                   "heart_rate_max_bpm": 78.0, "rr_mean_ms": 833.0,
                   "beats_detected": 91, "beats_analyzed": 89},
  "abnormality": {"status": "negative", "positive_categories": [],
                  "probabilities": {"NORM": 0.40, "CD": 0.73}},
  "rhythm": {"status": "non_af", "afib_detected": false, "afib_probability": 0.01},
  "pvc": {"status": "negative", "count": 0, "burden_percent": 0.0},
  "pac": {"status": "negative", "count": 0, "burden_percent": 0.0},
  "ambiguous_beats": 0,
  "models": [{"role": "quality", "available": true, "reason": ""}],
  "unavailable_models": [],
  "findings": ["…"],
  "limitations": ["…"],
  "safety": {"not_a_diagnosis": true, "single_lead": true}
}
```

It deliberately excludes raw waveform samples and direct patient identifiers.

## Cases handled by the template

`normal`, `afib`, `abnormality`, `afib_and_abnormality`, `pvc`, `pac`,
`pvc_and_pac`, `insufficient_quality`, `partial`, `unavailable`.

Risk level, red flags, confidence note and disclaimer are decided **in code**,
never by the LLM. A missing or insufficient section is never treated as a normal
finding.

## Switching to a real AI API

```dotenv
AI_ADVISOR_PROVIDER=api
AI_ADVISOR_API_URL=https://api.example.com/v1/chat/completions
AI_ADVISOR_API_KEY=...
AI_ADVISOR_MODEL=...
AI_ADVISOR_TIMEOUT_SECONDS=30
```

`RemoteAdvisor` sends an OpenAI-compatible chat-completions request:

* `system` = `SYSTEM_PROMPT` from `app/ai/prompt.py`;
* `user` = a compact JSON view of the request (no numeric detail the screen
  already shows);
* `temperature` = 0.2.

It accepts the standard `choices[0].message.content` envelope (including a
fenced JSON block) and keeps only
`headline/summary/recommendations` from the response. Any network, HTTP or
parsing failure falls back to template wording with `fallback_reason`; the
analysis itself is never lost. Cases without a wordable finding (unavailable,
insufficient quality) never call the LLM at all.

The stored `advice.input` means a future "regenerate advice" action can resend
the exact same evidence without re-running the five models.
