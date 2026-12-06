import type { ReactNode } from 'react'

import { getAbnormality, getBeatSection, getRhythm } from '@/shared/lib/analysis'
import { Badge } from '@/shared/ui'
import type { AnalysisResult } from '@/shared/types'

import { AbnormalityCard } from './AbnormalityCard'
import { BeatFindingsCard } from './BeatFindingsCard'
import { RhythmCard } from './RhythmCard'
import { formatCount, formatPercentage, formatProbability } from './analysisDisplay'
import { findingState, rhythmFindingState } from './reportStatus'

function rhythmDetail(analysis: AnalysisResult): string {
  const rhythm = getRhythm(analysis)
  const state = rhythmFindingState(analysis)
  if (!rhythm) return 'No rhythm section was stored for this analysis.'
  if (state.label === 'Detected') {
    return `AFib pattern in ${formatPercentage(
      rhythm.flagged_percentage_of_analyzed,
    )} of analyzed time (${formatProbability(rhythm.afib_probability)} peak score).`
  }
  if (state.label === 'Not detected') {
    return 'No AFib pattern crossed the model threshold in the analyzed windows.'
  }
  if (state.label === 'Inconclusive' && rhythm.coverage_limited) {
    return (
      rhythm.coverage_reason ||
      'No AFib pattern was detected, but the quality gate covered only part of the recording.'
    )
  }
  return rhythm.reason || 'The rhythm model did not produce an interpretable result.'
}

function beatDetail(analysis: AnalysisResult, kind: 'pvc' | 'pac'): string {
  const section = getBeatSection(analysis, kind)
  const state = findingState(section, 'beat')
  if (!section) return `No ${kind.toUpperCase()} section was stored for this analysis.`
  if (state.label === 'Detected') {
    return `${formatCount(section.count)} suspected ${kind.toUpperCase()} beat(s) · ${formatPercentage(
      section.burden_percent,
    )} of ${formatCount(section.analyzed_beats)} analyzed beats.`
  }
  if (state.label === 'Not detected') {
    return `No ${kind.toUpperCase()} beat crossed its threshold across ${formatCount(
      section.analyzed_beats,
    )} analyzed beats.`
  }
  return section.reason || 'The beat model did not produce an interpretable result.'
}

function morphologyDetail(analysis: AnalysisResult): string {
  const abnormality = getAbnormality(analysis)
  const state = findingState(abnormality, 'morphology')
  if (!abnormality) return 'No morphology section was stored for this analysis.'
  if (state.label === 'Detected') {
    return `Above-threshold pattern(s): ${(abnormality.positive_categories ?? []).join(', ')}.`
  }
  if (state.label === 'Not detected') {
    return abnormality.normal_pattern
      ? 'NORM pattern above threshold; no abnormality category crossed its threshold.'
      : 'No morphology category crossed its threshold in the analyzed windows.'
  }
  return abnormality.lead_verified === false || abnormality.reliability?.startsWith('limited')
    ? 'Lead placement is unverified; morphology scores are not clinically interpretable.'
    : abnormality.reason || 'Morphology was not assessed for this recording.'
}

function rowStatusLabel(analysis: AnalysisResult, kind: 'rhythm' | 'pvc' | 'pac' | 'morphology') {
  if (kind === 'rhythm') return rhythmFindingState(analysis)
  if (kind === 'morphology') return findingState(getAbnormality(analysis), 'morphology')
  return findingState(getBeatSection(analysis, kind), 'beat')
}

function FindingRow({
  label,
  status,
  detail,
  children,
}: {
  label: string
  status: { label: string; tone: 'ok' | 'warn' | 'bad' | 'info' | 'neutral' }
  detail: string
  children: ReactNode
}) {
  return (
    <details className="finding-row">
      <summary className="finding-row__summary">
        <span className="finding-row__name">{label}</span>
        <Badge tone={status.tone} dot={false}>
          {status.label}
        </Badge>
        <span className="finding-row__detail">{detail}</span>
        <span className="finding-row__chevron" aria-hidden="true">
          ⌄
        </span>
      </summary>
      <div className="finding-row__body">{children}</div>
    </details>
  )
}

/**
 * Compact screening findings table. The default view is one row per model with
 * a status and a single sentence; the detailed card for that model only appears
 * inside the expanded row.
 */
export function ScreeningFindings({ analysis }: { analysis: AnalysisResult }) {
  return (
    <section className="report-panel">
      <div className="report-panel__header">
        <div>
          <h2>Screening findings</h2>
          <p>One row per model. Expand a row for its thresholds, windows and beat events.</p>
        </div>
      </div>
      <div className="findings-table">
        <FindingRow
          label="Atrial fibrillation"
          status={rowStatusLabel(analysis, 'rhythm')}
          detail={rhythmDetail(analysis)}
        >
          <RhythmCard analysis={analysis} />
        </FindingRow>
        <FindingRow
          label="Premature ventricular contractions"
          status={rowStatusLabel(analysis, 'pvc')}
          detail={beatDetail(analysis, 'pvc')}
        >
          <BeatFindingsCard analysis={analysis} only="pvc" />
        </FindingRow>
        <FindingRow
          label="Premature atrial contractions"
          status={rowStatusLabel(analysis, 'pac')}
          detail={beatDetail(analysis, 'pac')}
        >
          <BeatFindingsCard analysis={analysis} only="pac" />
        </FindingRow>
        <FindingRow
          label="Morphology"
          status={rowStatusLabel(analysis, 'morphology')}
          detail={morphologyDetail(analysis)}
        >
          {rowStatusLabel(analysis, 'morphology').label === 'Inconclusive'
            ? <p className="muted">See technical details for experimental model scores.</p>
            : <AbnormalityCard analysis={analysis} />}
        </FindingRow>
      </div>
      <p className="report-panel__footnote">
        Statuses describe model output, not a diagnosis. A row marked “Model unavailable” or
        “Insufficient usable signal” is not a negative finding.
      </p>
    </section>
  )
}
