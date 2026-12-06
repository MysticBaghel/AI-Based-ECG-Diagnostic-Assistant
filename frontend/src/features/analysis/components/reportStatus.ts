import type { AnalysisResult, AnalysisState } from '@/shared/types'

export type StatusTone = 'ok' | 'warn' | 'bad' | 'info' | 'neutral'

export interface FindingState {
  label: string
  tone: StatusTone
}

interface SectionLike {
  status?: string | null
  available?: boolean | null
  reason?: string | null
  count?: number | null
  analyzed_beats?: number | null
  lead_verified?: boolean | null
  lead_status?: string | null
  reliability?: string | null
}

/**
 * One shared vocabulary for every model section. A missing section or a model
 * that did not run is never rendered as "not detected".
 */
export function findingState(
  section: SectionLike | null | undefined,
  kind: 'rhythm' | 'beat' | 'morphology',
): FindingState {
  if (!section) return { label: 'Model unavailable', tone: 'neutral' }
  const status = (section.status ?? '').toLowerCase()
  if (section.available === false || status === 'unavailable') {
    return { label: 'Model unavailable', tone: 'neutral' }
  }
  if (kind === 'morphology' && (section.lead_verified === false || (section.lead_status != null && section.lead_status !== 'verified') || section.reliability?.startsWith('limited'))) {
    return { label: 'Inconclusive', tone: 'info' }
  }
  if (status === 'limited') return { label: 'Inconclusive', tone: 'info' }
  if (status === 'insufficient_data') {
    return { label: 'Insufficient usable signal', tone: 'info' }
  }
  if (kind === 'rhythm' && status === 'afib') return { label: 'Detected', tone: 'warn' }
  if (status === 'positive') return { label: 'Detected', tone: 'warn' }
  if (kind === 'rhythm' && status === 'non_af') {
    return { label: 'Not detected', tone: 'ok' }
  }
  if (status === 'negative') {
    // A beat model that analyzed zero beats produced no evidence, not a
    // negative finding.
    if (kind === 'beat' && (section.analyzed_beats ?? 0) === 0) {
      return { label: 'Insufficient usable signal', tone: 'info' }
    }
    return { label: 'Not detected', tone: 'ok' }
  }
  return { label: 'Inconclusive', tone: 'info' }
}

/**
 * AFib result with recording coverage taken into account. A NON_AF result from
 * a recording where the quality gate excluded a large portion is a limited
 * assessment, not a green negative.
 */
/** Quality results are valid only for clinical/assessed runs, never for an
 * experimental run (including older stored experimental payloads). */
export function qualityAssessmentEnabled(analysis: AnalysisResult | null): boolean {
  if (!analysis) return false
  return (
    analysis.quality_assessed !== false &&
    analysis.analysis_mode !== 'research_ungated'
  )
}

export function rhythmFindingState(analysis: AnalysisResult): FindingState {
  const rhythm = analysis.rhythm
  const state = findingState(rhythm, 'rhythm')
  if (state.label === 'Not detected' && rhythm?.coverage_limited) {
    return { label: 'Inconclusive', tone: 'info' }
  }
  return state
}

export type OverallAssessment =
  | 'No significant patterns detected'
  | 'Abnormality patterns detected'
  | 'Limited assessment'
  | 'Insufficient usable signal'
  | 'Analysis unavailable'

export interface OverallState {
  label: OverallAssessment
  tone: StatusTone
  detail: string
}

function anyDetected(analysis: AnalysisResult): boolean {
  return (
    analysis.rhythm?.status === 'afib' ||
    findingState(analysis.abnormality, 'morphology').label === 'Detected' ||
    analysis.pvc?.status === 'positive' ||
    analysis.pac?.status === 'positive'
  )
}

function anyLimited(analysis: AnalysisResult): boolean {
  return (
    !qualityAssessmentEnabled(analysis) ||
    Boolean(analysis.rhythm?.coverage_limited) ||
    findingState(analysis.abnormality, 'morphology').label === 'Inconclusive' ||
    [analysis.rhythm, analysis.abnormality, analysis.pvc, analysis.pac].some(
      (section) =>
        !section ||
        section.available === false ||
        ['unavailable', 'insufficient_data', 'limited', 'unknown'].includes(
          (section.status ?? 'unknown').toLowerCase(),
        ),
    )
  )
}

/**
 * The single overall assessment shown at the top of the report. Warnings that
 * belong to one finding are not repeated here.
 */
export function overallAssessment(
  analysis: AnalysisResult | null,
  status: AnalysisState,
): OverallState {
  if (!analysis) {
    if (status === 'pending') {
      return {
        label: 'Analysis unavailable',
        tone: 'info',
        detail: 'The compute service is still processing this recording.',
      }
    }
    if (status === 'failed' || status === 'unavailable') {
      return {
        label: 'Analysis unavailable',
        tone: 'neutral',
        detail:
          status === 'failed'
            ? 'The compute service did not return a result. Retry the analysis.'
            : 'DSP or inference is not available on this deployment.',
      }
    }
    return {
      label: 'Analysis unavailable',
      tone: 'neutral',
      detail: 'Run the analysis to generate a screening report for this recording.',
    }
  }

  const quality = analysis.signal?.quality
  const qualityUnusable =
    quality?.usable === false ||
    quality?.status === 'unusable' ||
    analysis.status === 'unusable' ||
    analysis.status === 'insufficient_quality'

  if (qualityUnusable) {
    return {
      label: 'Insufficient usable signal',
      tone: 'bad',
      detail:
        quality?.reasons?.[0] ||
        'The recording did not contain enough clean signal for reliable automatic interpretation.',
    }
  }

  if (anyDetected(analysis)) {
    return {
      label: 'Abnormality patterns detected',
      tone: 'warn',
      detail:
        'At least one screening pattern crossed its model threshold. Clinical review is recommended; this is not a diagnosis.',
    }
  }

  if (!qualityAssessmentEnabled(analysis)) {
    return {
      label: 'Limited assessment',
      tone: 'info',
      detail:
        'Signal quality was not assessed in this experimental analysis. The four screening models analysed the complete recording; the results are not suitable for clinical interpretation.',
    }
  }

  if (analysis.status === 'partial' || anyLimited(analysis)) {
    return {
      label: 'Limited assessment',
      tone: 'info',
      detail:
        analysis.rhythm?.coverage_reason ||
        'At least one model did not produce a result or had too little usable signal, so a negative finding cannot be assumed.',
    }
  }

  if (
    analysis.rhythm?.status === 'non_af' &&
    analysis.abnormality?.status === 'negative' &&
    analysis.pvc?.status === 'negative' &&
    analysis.pac?.status === 'negative'
  ) {
    return {
      label: 'No significant patterns detected',
      tone: 'ok',
      detail:
        'No screened pattern crossed its threshold in the analyzed segments. This is not proof of health.',
    }
  }

  return {
    label: 'Limited assessment',
    tone: 'info',
    detail: 'The stored analysis does not contain enough completed sections for a full assessment.',
  }
}

export const METRIC_LABELS: Record<string, string> = {
  accuracy: 'Accuracy',
  balanced_accuracy: 'Balanced accuracy',
  precision: 'Precision',
  sensitivity: 'Sensitivity',
  specificity: 'Specificity',
  f1: 'F1 score',
  auroc: 'AUROC',
  average_precision: 'Average precision',
}

export function formatMetric(value: number | null | undefined, key: string): string {
  if (value == null || !Number.isFinite(value)) return '—'
  if (key === 'auroc' || key === 'average_precision') return value.toFixed(3)
  return `${(value * 100).toFixed(1)}%`
}
