"""Pydantic request/response models and per-sensor validation.

The ranges are the ones in `docs/api-contract.md` section 7. They are here, not
in the endpoints, so a malformed frame is rejected by the schema layer with a
422 that names the offending field - it never reaches the database and it never
becomes a 500.
"""

import uuid
from datetime import datetime, timezone
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.config import (
    MAX_ECG_SAMPLES_PER_CHUNK,
    MAX_FUTURE_SECONDS,
    MAX_PAYLOAD_BYTES,
    MIN_ECG_SAMPLE_RATE_HZ,
    MAX_ECG_SAMPLE_RATE_HZ,
)

SensorType = Literal["temperature", "spo2", "pulse", "motion"]

#: value range and the single canonical unit per sensor type
SENSOR_RULES: dict[str, tuple[float, float, str]] = {
    "temperature": (25.0, 45.0, "celsius"),
    "spo2": (50.0, 100.0, "percent"),
    "pulse": (20.0, 250.0, "bpm"),
    "motion": (0.0, 100.0, "a.u."),
}

#: spellings the firmware and the simulator actually send, normalised to the
#: canonical unit above. Everything else is a 422.
UNIT_ALIASES: dict[str, dict[str, str]] = {
    "temperature": {"celsius": "celsius", "c": "celsius", "°c": "celsius", "degc": "celsius"},
    "spo2": {"percent": "percent", "%": "percent", "pct": "percent"},
    "pulse": {"bpm": "bpm", "beats/min": "bpm", "beats_per_minute": "bpm"},
    "motion": {"a.u.": "a.u.", "au": "a.u.", "g": "a.u.", "arbitrary": "a.u."},
}

#: readings before 2000 are a clock that was never set, not data
EARLIEST_TIMESTAMP = datetime(2000, 1, 1, tzinfo=timezone.utc)

MAX_ECG_SAMPLE_MV = 20.0


class StrictModel(BaseModel):
    """Base for request bodies: unknown fields are ignored, never rejected.

    Firmware in the field cannot be redeployed in lockstep with this API, so a
    superset of the documented fields is accepted (documented in
    `docs/api-contract.md` section 2). Anything whose *value* is wrong is still
    a 422.
    """

    model_config = ConfigDict(extra="ignore")


def _as_utc(value: datetime) -> datetime:
    """A timestamp without an offset means UTC, not server-local time."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _check_timestamp(value: datetime | None, now: datetime | None = None) -> datetime:
    """Shared rule: not absurdly in the future, not before the year 2000."""
    now = now or datetime.now(timezone.utc)
    timestamp = _as_utc(value) if value is not None else now

    if timestamp < EARLIEST_TIMESTAMP:
        raise ValueError("timestamp is before 2000-01-01, refusing a clock that is not set")
    if (timestamp - now).total_seconds() > MAX_FUTURE_SECONDS:
        raise ValueError(
            f"timestamp is more than {MAX_FUTURE_SECONDS}s in the future"
        )
    return timestamp


# --- device endpoints -----------------------------------------------------


class SensorConnectRequest(StrictModel):
    firmware_version: str | None = Field(default=None, max_length=50)
    ip_address: str | None = Field(default=None, max_length=64)


class SensorConnectResponse(BaseModel):
    device_id: uuid.UUID
    owner_id: int
    last_seen: datetime
    online: bool
    firmware_version: str | None = None


class SensorDataRequest(StrictModel):
    session_id: uuid.UUID
    sensor_type: SensorType
    value: float
    unit: str = Field(min_length=1, max_length=20)
    recorded_at: datetime | None = None

    @field_validator("recorded_at")
    @classmethod
    def _timestamp_not_absurd(cls, value: datetime | None) -> datetime | None:
        return _check_timestamp(value) if value is not None else None

    @model_validator(mode="after")
    def _value_and_unit_in_range(self) -> "SensorDataRequest":
        low, high, canonical = SENSOR_RULES[self.sensor_type]

        if not low <= self.value <= high:
            raise ValueError(
                f"{self.sensor_type} must be between {low} and {high}, got {self.value}"
            )

        normalised = UNIT_ALIASES[self.sensor_type].get(self.unit.strip().lower())
        if normalised is None:
            raise ValueError(
                f"unit {self.unit!r} is not valid for {self.sensor_type}; "
                f"expected {canonical}"
            )
        self.unit = normalised
        return self


class SensorDataResponse(BaseModel):
    stored: bool
    duplicate: bool
    reading_id: uuid.UUID
    session_id: uuid.UUID
    sensor_type: str
    value: float
    unit: str
    recorded_at: datetime


class ECGChunkRequest(StrictModel):
    session_id: uuid.UUID
    chunk_index: Annotated[int, Field(ge=0, le=1_000_000)]
    start_time: datetime
    sample_rate_hz: Annotated[
        int, Field(ge=MIN_ECG_SAMPLE_RATE_HZ, le=MAX_ECG_SAMPLE_RATE_HZ)
    ]
    samples: Annotated[
        list[float], Field(min_length=1, max_length=MAX_ECG_SAMPLES_PER_CHUNK)
    ]

    @field_validator("start_time")
    @classmethod
    def _timestamp_not_absurd(cls, value: datetime) -> datetime:
        return _check_timestamp(value)

    @field_validator("samples")
    @classmethod
    def _samples_are_plausible_millivolts(cls, value: list[float]) -> list[float]:
        for index, sample in enumerate(value):
            if sample != sample or sample in (float("inf"), float("-inf")):
                raise ValueError(f"samples.{index} is not a finite number")
            if abs(sample) > MAX_ECG_SAMPLE_MV:
                raise ValueError(
                    f"samples.{index}={sample} is outside ±{MAX_ECG_SAMPLE_MV} mV"
                )
        return value

    @property
    def duration_seconds(self) -> float:
        return len(self.samples) / self.sample_rate_hz


class ECGChunkResponse(BaseModel):
    stored: bool
    duplicate: bool
    chunk_id: uuid.UUID
    session_id: uuid.UUID
    chunk_index: int
    sample_count: int
    sample_rate_hz: int
    start_time: datetime
    duration_seconds: float


# --- user endpoints -------------------------------------------------------


class DeviceStatus(BaseModel):
    device_id: uuid.UUID
    owner_id: int | None
    last_seen: datetime | None
    seconds_since_seen: float | None
    online: bool
    revoked: bool = False


class SensorStatusResponse(BaseModel):
    threshold_seconds: int
    devices: list[DeviceStatus]


class ReadingsResponse(BaseModel):
    session_id: uuid.UUID
    count: int
    readings: list[dict]


class ECGChunkView(BaseModel):
    chunk_id: uuid.UUID
    session_id: uuid.UUID
    device_id: uuid.UUID
    chunk_index: int
    sample_rate_hz: int
    sample_count: int
    start_time: datetime
    duration_seconds: float
    samples: list[float]


class ECGChunkSummary(BaseModel):
    """One chunk in a session's recording index - metadata only.

    The dashboard needs to know which chunks exist before it can ask for the
    samples of the ones it wants to draw. Sending every sample in an index
    response would turn a small listing into a multi-megabyte payload, so the
    index is metadata and the waveform is fetched chunk by chunk.
    """

    chunk_id: uuid.UUID
    chunk_index: int
    sample_rate_hz: int
    sample_count: int
    start_time: datetime
    duration_seconds: float


class ECGChunkListResponse(BaseModel):
    session_id: uuid.UUID
    count: int
    chunks: list[ECGChunkSummary]


# --- internal registry endpoints -----------------------------------------


class SessionRegistration(BaseModel):
    """What Django pushes. `extra="ignore"` so Django may send more later.

    ``doctor_ids`` was removed with the hospital workflow. A legacy Django that
    still sends it is accepted and ignored, so a rolling deploy does not break
    session registration.
    """

    model_config = ConfigDict(extra="ignore")

    session_id: uuid.UUID
    patient_id: int
    device_id: uuid.UUID
    status: Literal["active", "completed", "aborted"] = "active"


class SessionRegistrationResponse(BaseModel):
    session_id: uuid.UUID
    status: str
    known: bool


class RevokeDeviceRequest(StrictModel):
    reason: str | None = Field(default=None, max_length=200)


class RevokeDeviceResponse(BaseModel):
    device_id: uuid.UUID
    revoked: bool


# --- analysis -------------------------------------------------------------


class ModelInfo(BaseModel):
    """Identity and readiness of one of the five models."""

    id: str | None = None
    role: str | None = None
    name: str | None = None
    version: str | None = None
    sha256: str | None = None
    available: bool = False
    reason: str = ""
    sampling_rate_hz: int | None = None
    window_seconds: float | None = None
    threshold: float | None = None
    thresholds: dict[str, float] | None = None
    preprocessing_confidence: str | None = None
    architecture: str | None = None
    dataset: str | None = None


class TimeRegion(BaseModel):
    """A contiguous span of recording time, with an optional exclusion reason."""

    start_seconds: float
    end_seconds: float
    timestamp_start: str | None = None
    timestamp_end: str | None = None
    reason: str | None = None


class QualityWindow(BaseModel):
    start_seconds: float
    end_seconds: float
    timestamp_start: str | None = None
    timestamp_end: str | None = None
    noise_probability: float | None = None
    noise_score: float | None = None
    quality_score: float | None = None
    clean: bool = False


class SignalQuality(BaseModel):
    """The combined quality gate: Model 5's mask plus the DSP checks.

    ``status`` is the authoritative field. ``score``/``level``/``reasons`` keep
    their historical DSP meaning for older stored analyses; ``source`` says
    whether the mask came from the model or the DSP fallback.
    """

    status: str = "unusable"
    usable: bool = False
    score: float | None = None
    level: str = "unknown"
    reasons: list[str] = Field(default_factory=list)
    flatline: bool = False
    clipping: bool = False
    missing_samples: int = 0
    usable_seconds: float = 0.0
    unusable_seconds: float = 0.0
    usable_percentage: float = 0.0
    #: The quality model's own clean fraction; in research mode this differs
    #: from ``usable_percentage``, which is the analysed coverage.
    diagnostic_usable_seconds: float | None = None
    diagnostic_usable_percentage: float | None = None
    usable_regions: list[TimeRegion] = Field(default_factory=list)
    excluded_regions: list[TimeRegion] = Field(default_factory=list)
    #: Present only when the development gate bypass ran.
    diagnostic_excluded_regions: list[TimeRegion] = Field(default_factory=list)
    windows: list[QualityWindow] = Field(default_factory=list)
    model: ModelInfo | None = None
    source: str = "dsp"
    gate_applied: bool = True
    assessed: bool = True


class AnalysisSignal(BaseModel):
    sample_rate_hz: int | None = None
    sample_count: int = 0
    duration_seconds: float = 0.0
    chunks: int = 0
    quality: SignalQuality = Field(default_factory=SignalQuality)
    filtering_note: str = ""


class AnalysisMeasurements(BaseModel):
    heart_rate_bpm: float | None = None
    heart_rate_min_bpm: float | None = None
    heart_rate_max_bpm: float | None = None
    rr_intervals_ms: list[float] = Field(default_factory=list)
    rr_mean_ms: float | None = None
    rr_std_ms: float | None = None
    rmssd_ms: float | None = None
    pnn50_percent: float | None = None
    beats_detected: int = 0
    beats_analyzed: int | None = None
    r_peak_seconds: list[float] = Field(default_factory=list)
    r_peak_samples: list[int] = Field(default_factory=list)
    source: str | None = None


class RecordingInfo(BaseModel):
    input_source: str = "device"
    duration_seconds: float = 0.0
    sample_rate_hz: int | None = None
    sample_count: int = 0
    chunks: int = 0
    analyzed_seconds: float = 0.0
    usable_seconds: float = 0.0
    unusable_seconds: float = 0.0
    usable_percentage: float = 0.0


class AbnormalityClass(BaseModel):
    probability: float | None = None
    threshold: float | None = None
    positive: bool = False
    windows_positive: int = 0
    windows_total: int = 0


class AbnormalityWindow(BaseModel):
    start_seconds: float
    end_seconds: float
    probabilities: dict[str, float] = Field(default_factory=dict)
    positive_categories: list[str] = Field(default_factory=list)


class AbnormalitySection(BaseModel):
    """Model 1: multi-label PTB-XL patterns. Never reduced to one class."""

    status: str = "unavailable"
    available: bool = False
    reason: str = ""
    model: ModelInfo | None = None
    classes: dict[str, AbnormalityClass] = Field(default_factory=dict)
    positive_categories: list[str] = Field(default_factory=list)
    #: NORM crossed its threshold. Kept separate from `positive_categories`,
    #: which only contains true abnormality superclasses (MI/STTC/CD/HYP).
    normal_pattern: bool | None = None
    windows: list[AbnormalityWindow] = Field(default_factory=list)
    lead: str | None = None
    lead_status: str | None = None
    lead_verified: bool | None = None
    reliability: str | None = None
    amplitude: dict[str, Any] | None = None
    lead_warning: str | None = None


class RhythmWindow(BaseModel):
    start_seconds: float
    end_seconds: float
    afib_probability: float | None = None
    positive: bool = False
    threshold: float | None = None


class RhythmSection(BaseModel):
    status: str = "unavailable"
    available: bool = False
    reason: str = ""
    afib_detected: bool | None = None
    afib_probability: float | None = None
    coverage_percentage: float | None = None
    coverage_limited: bool = False
    coverage_reason: str | None = None
    model: ModelInfo | None = None
    windows: list[RhythmWindow] = Field(default_factory=list)
    regions: list[TimeRegion] = Field(default_factory=list)
    flagged_seconds: float = 0.0
    flagged_percentage_of_analyzed: float = 0.0
    note: str | None = None


class BeatEvent(BaseModel):
    beat_index: int
    sample: int
    source_sample: int | None = None
    seconds: float
    timestamp: str | None = None
    probability: float | None = None
    threshold: float | None = None
    classification: str | None = None
    quality: str | None = None


class BeatSection(BaseModel):
    """Models 3/4: one binary section per beat model. ``count`` is null when
    the model could not run - it is never zero as a stand-in for missing data."""

    status: str = "unavailable"
    available: bool = False
    reason: str = ""
    model: ModelInfo | None = None
    count: int | None = None
    burden_percent: float | None = None
    analyzed_beats: int | None = None
    ambiguous_beats: int | None = None
    beats: list[BeatEvent] = Field(default_factory=list)
    afib_context_note: str | None = None


class TimelineBeat(BaseModel):
    beat_index: int
    sample: int
    source_sample: int | None = None
    seconds: float
    timestamp: str | None = None
    rr_previous_s: float | None = None
    rr_next_s: float | None = None
    quality: str | None = None
    analyzed: bool = False
    reason: str = ""
    pvc_probability: float | None = None
    pvc_positive: bool | None = None
    pvc_threshold: float | None = None
    pac_probability: float | None = None
    pac_positive: bool | None = None
    pac_threshold: float | None = None
    pac_reliability: str | None = None
    classification: str | None = None


class AmbiguousBeat(BaseModel):
    beat_index: int
    seconds: float
    pvc_probability: float | None = None
    pac_probability: float | None = None
    reason: str = "both_models_positive"


class BeatsSection(BaseModel):
    timeline: list[TimelineBeat] = Field(default_factory=list)
    ambiguous: list[AmbiguousBeat] = Field(default_factory=list)
    analyzed_beats: int = 0
    detected_beats: int = 0


class UnavailableModel(BaseModel):
    role: str
    id: str | None = None
    reason: str = ""


class AdviceResult(BaseModel):
    """The AI advisory (template today, external API later)."""

    available: bool = False
    reason: str = ""
    provider: str = ""
    provider_model: str | None = None
    prompt_version: str = ""
    generated_at: datetime | None = None
    case: str = "unavailable"
    risk_level: Literal["low", "moderate", "high", "unknown"] = "unknown"
    headline: str = ""
    summary: str = ""
    recommendations: list[str] = Field(default_factory=list)
    red_flags: list[str] = Field(default_factory=list)
    confidence_note: str = ""
    disclaimer: str = ""
    input: dict = Field(default_factory=dict)
    latency_ms: int | None = None
    fallback_reason: str | None = None


class AnalysisRunRequest(BaseModel):
    """Options for one analysis run.

    Quality gating is mandatory for clinical screening. ``apply_quality_gate``
    may only be false for a simulator/CSV research recording; the endpoint
    refuses it for a device recording.
    """

    apply_quality_gate: bool = True


class AnalysisResponse(BaseModel):
    """The unified analysis contract consumed by Django, React and the PDF.

    ``ml``/``ai`` exist only so an analysis stored before the five-model
    integration still renders instead of losing its old block; new analyses do
    not populate them.
    """

    session_id: uuid.UUID
    analysis_version: int
    schema_version: str = ""
    pipeline_version: str = ""
    status: Literal[
        "completed", "partial", "insufficient_quality", "unusable", "failed"
    ]
    analysis_mode: Literal["clinical", "research_ungated"] = "clinical"
    quality_gate_applied: bool = True
    quality_assessed: bool = True
    analyzed_at: datetime
    #: Wall-clock cost of the pipeline; useful for capacity planning.
    analysis_duration_seconds: float | None = None
    recording: RecordingInfo = Field(default_factory=RecordingInfo)
    signal: AnalysisSignal
    measurements: AnalysisMeasurements
    abnormality: AbnormalitySection = Field(default_factory=AbnormalitySection)
    rhythm: RhythmSection = Field(default_factory=RhythmSection)
    pvc: BeatSection = Field(default_factory=BeatSection)
    pac: BeatSection = Field(default_factory=BeatSection)
    beats: BeatsSection = Field(default_factory=BeatsSection)
    models: list[ModelInfo] = Field(default_factory=list)
    unavailable_models: list[UnavailableModel] = Field(default_factory=list)
    findings: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    quality_limitations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    #: Historical held-out test evaluation (static, from ml/evaluation.json).
    model_evaluation: dict[str, Any] = Field(default_factory=dict)
    #: Evaluation against this recording's annotations, when one was attached.
    recording_evaluation: dict[str, Any] = Field(default_factory=dict)
    #: Gated/ungated comparison when the other mode has been run before.
    comparison: dict[str, Any] = Field(default_factory=dict)
    advice: AdviceResult = Field(default_factory=AdviceResult)
    simulation: dict | None = None
    #: legacy blocks, readable but never written by the current pipeline
    ml: dict | None = None
    ai: dict | None = None


class MLPredictionRecord(BaseModel):
    """One stored five-model analysis run, for audit and history."""

    id: uuid.UUID
    session_id: uuid.UUID
    analysis_version: int
    created_at: datetime
    pipeline_version: str | None = None
    model_name: str | None = None
    model_version: str | None = None
    model_sha256: str | None = None
    predicted_class: str | None = None
    predicted_label: str | None = None
    confidence: float | None = None
    quality_status: str | None = None
    quality_score: float | None = None
    usable_percentage: float | None = None
    heart_rate_bpm: float | None = None
    afib_detected: bool | None = None
    afib_probability: float | None = None
    pvc_count: int | None = None
    pac_count: int | None = None
    ambiguous_beat_count: int | None = None
    window_count: int = 0
    signal_duration_seconds: float | None = None
    advisor_provider: str | None = None
    advice_risk_level: str | None = None
    ml: dict = Field(default_factory=dict)
    advice: dict = Field(default_factory=dict)


class MLPredictionListResponse(BaseModel):
    session_id: uuid.UUID
    count: int
    predictions: list[MLPredictionRecord]


class ScenarioInfo(BaseModel):
    """One choice in the dashboard's simulator picker."""

    key: str
    label: str
    description: str
    heart_rate_bpm: float


class SimulationStartRequest(StrictModel):
    """Start a scenario on an active session.

    ``duration_seconds`` is optional: a short demo run ends on its own, and
    omitting it streams until the operator stops it (or the recording ends).
    """

    scenario: str = Field(min_length=1, max_length=40)
    duration_seconds: float | None = Field(default=None, ge=1.0, le=600.0)


class SimulationStatusResponse(BaseModel):
    session_id: uuid.UUID
    running: bool
    #: never = this session has not been simulated
    status: Literal[
        "never", "running", "stopped", "completed", "failed", "interrupted"
    ]
    scenario: str | None = None
    label: str | None = None
    started_at: datetime | None = None
    stopped_at: datetime | None = None
    duration_seconds: float | None = None
    elapsed_seconds: float = 0.0
    chunks_sent: int = 0
    readings_sent: int = 0
    error: str | None = None


class ReplayStartedResponse(SimulationStatusResponse):
    """What the server read out of an uploaded CSV, alongside the run status.

    The parser makes guesses (time unit, which column is which, the sample
    rate); reporting them here is what stops an operator from wondering why the
    trace looks wrong.
    """

    source_rate_hz: float
    #: the rate the samples are stored and analysed at (the file's own rate
    #: unless it was outside the API's 100-2000 Hz window)
    sample_rate_hz: int
    sample_count: int
    notes: list[str] = Field(default_factory=list)


class InternalECGChunk(BaseModel):
    chunk_index: int
    start_time: datetime
    sample_rate_hz: int
    samples: list[float]


class InternalECGResponse(BaseModel):
    session_id: uuid.UUID
    sample_rate_hz: int | None
    sample_count: int
    chunks: list[InternalECGChunk]


class InternalECGSummaryResponse(BaseModel):
    """Cheap recording facts Django needs when it closes a session."""

    session_id: uuid.UUID
    sample_rate_hz: int | None
    sample_count: int
    chunk_count: int
    duration_seconds: float
    last_sample_time: datetime | None


class AnalysisStatusResponse(BaseModel):
    available: bool
    dsp: str = "deterministic"
    model_name: str | None = None
    model_version: str | None = None
    reason: str = ""
    advisor_provider: str = ""
    advisor_available: bool = False
    advisor_reason: str = ""


__all__ = [
    "AbnormalityClass",
    "AbnormalitySection",
    "AbnormalityWindow",
    "AdviceResult",
    "AmbiguousBeat",
    "AnalysisMeasurements",
    "AnalysisResponse",
    "AnalysisSignal",
    "AnalysisStatusResponse",
    "BeatEvent",
    "BeatSection",
    "BeatsSection",
    "ModelInfo",
    "QualityWindow",
    "RecordingInfo",
    "RhythmSection",
    "RhythmWindow",
    "TimeRegion",
    "TimelineBeat",
    "UnavailableModel",
    "ECGChunkRequest",
    "ECGChunkListResponse",
    "ECGChunkResponse",
    "ECGChunkSummary",
    "ECGChunkView",
    "InternalECGChunk",
    "InternalECGResponse",
    "InternalECGSummaryResponse",
    "MAX_PAYLOAD_BYTES",
    "MLPredictionListResponse",
    "MLPredictionRecord",
    "ReadingsResponse",
    "RevokeDeviceRequest",
    "RevokeDeviceResponse",
    "SENSOR_RULES",
    "ScenarioInfo",
    "SensorConnectRequest",
    "SensorConnectResponse",
    "SensorDataRequest",
    "SensorDataResponse",
    "SensorStatusResponse",
    "SensorType",
    "SessionRegistration",
    "SessionRegistrationResponse",
    "SignalQuality",
    "ReplayStartedResponse",
    "SimulationStartRequest",
    "SimulationStatusResponse",
]


class AnnotationStatus(BaseModel):
    """What the server accepted from an optional ground-truth annotation CSV."""

    session_id: uuid.UUID
    filename: str | None = None
    annotation_kind: Literal["intervals", "beats"]
    row_count: int
