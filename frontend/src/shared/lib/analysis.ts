import type {
  AbnormalitySection,
  AnalysisResult,
  BeatSection,
  MLResult,
  ModelInfo,
  RhythmSection,
  SignalQuality,
} from '@/shared/types'

/**
 * Return the legacy ML result for an analysis, including payloads stored before
 * the 1-D CNN integration (which used an `ai` block with fewer fields).
 *
 * New analyses have no `ml` block; the five-model sections have their own
 * helper functions and cards.
 */
export function getMLResult(analysis: AnalysisResult | null | undefined): MLResult | null {
  if (!analysis) return null
  if (analysis.ml) return analysis.ml
  const legacy = analysis.ai
  if (!legacy) return null
  return {
    available: legacy.available,
    reason: legacy.reason,
    model_name: legacy.model_name,
    model_version: legacy.model_version,
    model_sha256: null,
    architecture: 'legacy classifier',
    device: null,
    classes: legacy.classes,
    class_labels: Object.fromEntries(legacy.classes.map((code) => [code, code])),
    predicted_class: legacy.predicted_class,
    predicted_label: legacy.predicted_class,
    confidence: legacy.predicted_class
      ? (legacy.probabilities?.[legacy.predicted_class] ?? null)
      : null,
    probabilities: legacy.probabilities,
    window_count: 0,
    window_seconds: 0,
    signal_duration_seconds: 0,
    analyzed_at: legacy.analyzed_at,
  }
}

/** Model 1 section, or null when the stored analysis predates it. */
export function getAbnormality(
  analysis: AnalysisResult | null | undefined,
): AbnormalitySection | null {
  return analysis?.abnormality ?? null
}

/** Model 2 section, or null when the stored analysis predates it. */
export function getRhythm(analysis: AnalysisResult | null | undefined): RhythmSection | null {
  return analysis?.rhythm ?? null
}

/** The quality gate section, or null when no signal quality was stored. */
export function getQuality(analysis: AnalysisResult | null | undefined): SignalQuality | null {
  return analysis?.signal?.quality ?? null
}

/**
 * Models 3/4 section. `kind` is explicit so a missing PVC section never falls
 * back to the PAC section (their counts are not interchangeable).
 */
export function getBeatSection(
  analysis: AnalysisResult | null | undefined,
  kind: 'pvc' | 'pac',
): BeatSection | null {
  return analysis?.[kind] ?? null
}

/**
 * The five models that are present in a stored result, from the top-level
 * `models` list when available, otherwise derived from each section's model
 * block so an older stored payload still lists what it ran.
 */
export function getModels(analysis: AnalysisResult | null | undefined): ModelInfo[] {
  if (!analysis) return []
  if (analysis.models && analysis.models.length > 0) return analysis.models

  const sections: Array<[string, ModelInfo | null | undefined]> = [
    ['abnormality', analysis.abnormality?.model],
    ['rhythm', analysis.rhythm?.model],
    ['pvc', analysis.pvc?.model],
    ['pac', analysis.pac?.model],
    ['quality', analysis.signal?.quality?.model],
  ]
  return sections
    .filter((entry): entry is [string, ModelInfo] => Boolean(entry[1]))
    .map(([role, model]) => ({ ...model, role: model.role ?? role }))
}

/**
 * True when the stored payload only has the legacy single-classifier blocks.
 * Used to explain why the new section cards are empty instead of implying that
 * the five models produced no findings.
 */
export function isLegacyAnalysis(analysis: AnalysisResult | null | undefined): boolean {
  if (!analysis) return false
  const hasUnifiedSection = Boolean(
    analysis.abnormality ||
      analysis.rhythm ||
      analysis.pvc ||
      analysis.pac ||
      analysis.beats ||
      (analysis.models && analysis.models.length > 0),
  )
  return !hasUnifiedSection && Boolean(analysis.ml || analysis.ai)
}
