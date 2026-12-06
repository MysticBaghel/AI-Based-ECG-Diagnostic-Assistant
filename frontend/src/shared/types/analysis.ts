/**
 * Unified analysis contract (`unified-analysis/v1`) produced by the FastAPI
 * five-model pipeline and stored verbatim by Django.
 *
 * Older stored analyses only carry `signal`, `measurements` and (optionally)
 * the legacy `ml`/`ai` blocks. Every new section is therefore optional: a card
 * must degrade to "unavailable" rather than pretend a missing model returned a
 * negative result.
 */

/**
 * What the sessions API reports. Django's `analysis_status` predates the
 * unified pipeline; `partial` and `insufficient_quality` were added with it.
 * `not_run` exists only in the UI (`analysis_status` is null before a run).
 */
export type AnalysisState =
  | 'not_run'
  | 'pending'
  | 'completed'
  | 'partial'
  | 'insufficient_quality'
  | 'unusable'
  | 'failed'
  | 'unavailable'

/** The overall status stored inside the analysis payload itself. */
export type AnalysisStatus =
  | 'completed'
  | 'partial'
  | 'insufficient_quality'
  | 'unusable'
  | 'failed'

/** A contiguous span of recording time, optionally with an exclusion reason. */
export interface TimeRegion {
  start_seconds: number
  end_seconds: number
  reason?: string | null
}

/** One 10 s window scored by the signal-quality model. */
export interface QualityWindow {
  start_seconds: number
  end_seconds: number
  timestamp_start?: string | null
  timestamp_end?: string | null
  noise_probability?: number | null
  noise_score: number | null
  quality_score: number | null
  clean: boolean
}

/** Identity and readiness of one of the five models. */
export interface ModelInfo {
  id?: string | null
  role?: string | null
  name?: string | null
  version?: string | null
  sha256?: string | null
  available: boolean
  reason: string
  sampling_rate_hz?: number | null
  window_seconds?: number | null
  threshold?: number | null
  thresholds?: Record<string, number> | null
  preprocessing_confidence?: string | null
  architecture?: string | null
  dataset?: string | null
}

export interface SignalQuality {
  /* DSP fields kept from the pre-integration contract */
  score: number | null
  level: string
  usable: boolean
  reasons: string[]
  flatline?: boolean
  clipping?: boolean
  missing_samples?: number
  /* Five-model quality gate */
  status?: string
  usable_seconds?: number
  unusable_seconds?: number
  usable_percentage?: number
  diagnostic_usable_seconds?: number | null
  diagnostic_usable_percentage?: number | null
  usable_regions?: TimeRegion[]
  excluded_regions?: TimeRegion[]
  /** Present only when the development gate bypass ran; diagnostics only. */
  diagnostic_excluded_regions?: TimeRegion[]
  windows?: QualityWindow[]
  model?: ModelInfo | null
  source?: string
  sha256?: string | null
  gate_applied?: boolean
  assessed?: boolean
}

export interface AnalysisSignal {
  sample_rate_hz: number | null
  sample_count: number
  duration_seconds: number
  chunks: number
  quality: SignalQuality
  filtering_note: string
}

export interface AnalysisMeasurements {
  heart_rate_bpm: number | null
  heart_rate_min_bpm?: number | null
  heart_rate_max_bpm?: number | null
  rr_intervals_ms: number[]
  rr_mean_ms: number | null
  rr_std_ms: number | null
  rmssd_ms: number | null
  pnn50_percent: number | null
  beats_detected: number
  beats_analyzed?: number | null
  r_peak_seconds: number[]
  r_peak_samples?: number[]
  source?: string | null
}

export interface RecordingInfo {
  input_source: string
  duration_seconds: number
  sample_rate_hz: number | null
  sample_count: number
  chunks: number
  analyzed_seconds: number
  usable_seconds: number
  unusable_seconds: number
  usable_percentage: number
}

export interface AbnormalityClass {
  probability: number | null
  threshold: number | null
  positive: boolean
  windows_positive: number
  windows_total: number
}

export interface AbnormalityWindow {
  start_seconds: number
  end_seconds: number
  probabilities: Record<string, number>
  positive_categories: string[]
}

/** Model 1: multi-label PTB-XL patterns. Never reduced to a single class. */
export interface AbnormalitySection {
  status: string
  available: boolean
  reason: string
  model?: ModelInfo | null
  classes?: Record<string, AbnormalityClass>
  positive_categories?: string[]
  /** NORM crossed its threshold, kept separate from true abnormalities. */
  normal_pattern?: boolean | null
  windows?: AbnormalityWindow[]
  lead?: string | null
  /** `verified` only when the recording explicitly declared PTB-XL's lead. */
  lead_status?: string | null
  lead_verified?: boolean | null
  reliability?: string | null
  amplitude?: AmplitudeCalibration | null
  lead_warning?: string | null
}

export interface AmplitudeCalibration {
  calibrated: boolean
  units: string
  peak_to_peak?: number | null
  p99_absolute?: number | null
  reason: string
}

/* --- Historical and recording-specific model evaluation ---------------- */

export interface BinaryConfusionMatrix {
  /** rows are actual class, columns are predicted class. */
  matrix: [[number, number], [number, number]]
  classes: [string, string]
}

export interface EvaluationMetrics {
  accuracy?: number | null
  balanced_accuracy?: number | null
  precision?: number | null
  sensitivity?: number | null
  specificity?: number | null
  f1?: number | null
  auroc?: number | null
  average_precision?: number | null
}

export interface EvaluationModel {
  id: string
  name: string
  version: string
  architecture?: string | null
  dataset: string
  evaluation_unit: string
  classes?: string[]
  positive_class?: string | null
  threshold?: number | null
  thresholds?: Record<string, number>
  sample_count: number | null
  confusion_matrix_available: boolean
  confusion_matrix: [[number, number], [number, number]] | null
  confusion_matrix_axis?: { rows: string; columns: string }
  unavailable_reason?: string | null
  per_class?: Record<
    string,
    {
      threshold: number
      auroc: number | null
      average_precision: number | null
      sensitivity: number | null
      specificity: number | null
      confusion_matrix: null
    }
  >
  metrics?: EvaluationMetrics
  available_metrics?: string[]
  notes?: string[]
  source_artifact?: string | null
}

export interface ModelEvaluationDocument {
  available: boolean
  reason?: string
  schema_version?: string
  provenance?: string
  generated_at?: string
  models?: Record<string, EvaluationModel>
}

export interface RecordingEvaluationResult {
  available: boolean
  reason?: string
  unit?: string
  matrix?: [[number, number], [number, number]] | null
  sample_count?: number
  unmatched_predictions?: number
  unevaluated_annotations?: number
  annotations_not_analyzed?: number
  unevaluated_count?: number
  excluded_positive_seconds?: number | null
  excluded_positive_intervals?: Array<{
    start_seconds: number
    end_seconds: number
    uncovered_seconds: number
  }>
  limited_by_excluded_ground_truth?: boolean | null
  metrics?: EvaluationMetrics
  per_class?: Record<
    string,
    {
      matrix: [[number, number], [number, number]]
      sample_count: number
      unevaluated_count?: number
      metrics: EvaluationMetrics
    }
  >
}

export interface RecordingEvaluation {
  available: boolean
  reason: string
  models: Record<string, RecordingEvaluationResult>
}

export interface RhythmWindow {
  start_seconds: number
  end_seconds: number
  afib_probability: number | null
  positive: boolean
  threshold: number | null
}

/** Model 2: AFib screening. */
export interface RhythmSection {
  status: string
  available: boolean
  reason: string
  afib_detected?: boolean | null
  afib_probability?: number | null
  model?: ModelInfo | null
  windows?: RhythmWindow[]
  regions?: TimeRegion[]
  flagged_seconds?: number
  flagged_percentage_of_analyzed?: number
  coverage_percentage?: number | null
  coverage_limited?: boolean | null
  coverage_reason?: string | null
  note?: string | null
}

/** One beat detected by the PVC/PAC models. */
export interface BeatEvent {
  beat_index: number
  sample: number
  source_sample?: number | null
  seconds: number
  timestamp?: string | null
  probability?: number | null
  classification?: string | null
  quality?: string | null
}

/**
 * Models 3/4: one binary section per beat model.
 *
 * `count` is null when the model could not run – never zero as a stand-in for
 * missing data.
 */
export interface BeatSection {
  status: string
  available: boolean
  reason: string
  model?: ModelInfo | null
  count?: number | null
  burden_percent?: number | null
  analyzed_beats?: number | null
  ambiguous_beats?: number | null
  beats?: BeatEvent[]
  afib_context_note?: string | null
}

export interface TimelineBeat {
  beat_index: number
  sample: number
  source_sample?: number | null
  seconds: number
  timestamp?: string | null
  rr_previous_s?: number | null
  rr_next_s?: number | null
  quality?: string | null
  analyzed: boolean
  reason: string
  pvc_probability?: number | null
  pvc_positive?: boolean | null
  pvc_threshold?: number | null
  pac_probability?: number | null
  pac_positive?: boolean | null
  pac_threshold?: number | null
  pac_reliability?: string | null
  classification?: string | null
}

export interface AmbiguousBeat {
  beat_index: number
  seconds: number
  pvc_probability?: number | null
  pac_probability?: number | null
  reason?: string
}

export interface BeatsSection {
  timeline?: TimelineBeat[]
  ambiguous?: AmbiguousBeat[]
  analyzed_beats?: number
  detected_beats?: number
}

export interface UnavailableModel {
  role: string
  id?: string | null
  reason: string
}

export type AdviceRisk = 'low' | 'moderate' | 'high' | 'unknown'

/** The AI advisory (deterministic template now, external API later). */
export interface AdviceResult {
  available: boolean
  reason: string
  provider: string
  provider_model: string | null
  prompt_version: string
  generated_at: string | null
  case: string
  risk_level: AdviceRisk
  headline: string
  summary: string
  recommendations: string[]
  red_flags: string[]
  confidence_note: string
  disclaimer: string
  input: Record<string, unknown>
  latency_ms?: number | null
  is_demonstration?: boolean
  fallback_reason?: string | null
}

/** The old single 1-D CNN classification, kept for stored analyses. */
export interface MLResult {
  available: boolean
  reason: string
  model_name: string | null
  model_version: string | null
  model_sha256: string | null
  architecture: string
  device: string | null
  classes: string[]
  class_labels: Record<string, string>
  predicted_class: string | null
  predicted_label: string | null
  confidence: number | null
  probabilities: Record<string, number> | null
  window_count: number
  window_seconds: number
  signal_duration_seconds: number
  analyzed_at: string | null
}

/**
 * Pre-CNN analysis payload. Kept optional so an analysis stored before the
 * integration still renders instead of crashing the page.
 */
export interface AIResult {
  available: boolean
  reason: string
  model_name: string | null
  model_version: string | null
  classes: string[]
  predicted_class: string | null
  probabilities: Record<string, number> | null
  analyzed_at: string | null
}

export type AnalysisMode = 'clinical' | 'research_ungated'

export interface ComparisonQuality {
  gate_applied: boolean
  assessed?: boolean
  status: string | null
  usable_seconds: number | null
  unusable_seconds: number | null
  usable_percentage: number | null
  diagnostic_usable_percentage?: number | null
  diagnostic_noisy_seconds?: number | null
  excluded_seconds?: number | null
  quality_windows?: number
  noisy_windows?: number
}

export interface ComparisonPredictions {
  status?: string | null
  rhythm_status?: string | null
  afib_detected?: boolean | null
  afib_probability?: number | null
  flagged_percentage_of_analyzed?: number | null
  coverage_limited?: boolean | null
  coverage_reason?: string | null
  abnormality_status?: string | null
  positive_categories?: string[]
  normal_pattern?: boolean | null
  pvc_status?: string | null
  pvc_count?: number | null
  pvc_burden?: number | null
  pvc_analyzed?: number | null
  pac_status?: string | null
  pac_count?: number | null
  pac_burden?: number | null
  pac_analyzed?: number | null
}

export interface AnalysisComparison {
  available: boolean
  current_mode: AnalysisMode
  previous_mode?: AnalysisMode
  previous_analysis_version?: number | null
  reason?: string
  quality?: Partial<Record<AnalysisMode, ComparisonQuality>>
  predictions?: Partial<Record<AnalysisMode, ComparisonPredictions>>
  recording_evaluation?: Partial<Record<AnalysisMode, RecordingEvaluation>>
  notes?: string[]
}

export interface AnalysisResult {
  session_id: string
  analysis_version: number
  schema_version?: string
  pipeline_version?: string
  status: AnalysisStatus
  analysis_mode?: AnalysisMode
  quality_gate_applied?: boolean
  quality_assessed?: boolean
  analyzed_at: string
  recording?: RecordingInfo
  signal: AnalysisSignal
  measurements: AnalysisMeasurements
  abnormality?: AbnormalitySection
  rhythm?: RhythmSection
  pvc?: BeatSection
  pac?: BeatSection
  beats?: BeatsSection
  models?: ModelInfo[]
  unavailable_models?: UnavailableModel[]
  findings: string[]
  conflicts?: string[]
  quality_limitations?: string[]
  warnings?: string[]
  limitations: string[]
  advice?: AdviceResult
  /** Historical held-out evaluation of the exact deployed artifacts. */
  model_evaluation?: ModelEvaluationDocument
  /** Evaluation against this recording's annotations; unavailable by default. */
  recording_evaluation?: RecordingEvaluation
  comparison?: AnalysisComparison
  simulation?: Record<string, unknown> | null
  analysis_duration_seconds?: number | null
  /** Legacy blocks: readable but never written by the current pipeline. */
  ml?: MLResult
  ai?: AIResult
}
