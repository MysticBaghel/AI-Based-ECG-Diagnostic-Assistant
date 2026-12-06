import { getAbnormality, getBeatSection, getQuality, getRhythm } from '@/shared/lib/analysis'
import type { AnalysisResult } from '@/shared/types'

import { overallAssessment, qualityAssessmentEnabled } from './reportStatus'

const DISCLAIMER =
  'This report is an AI-assisted screening aid, not a medical diagnosis. A qualified clinician must interpret the ECG in clinical context.'

/**
 * One concise recommendation section derived from the actual result. The same
 * warning is not repeated in every card above; the screening disclaimer appears
 * here once.
 */
export function RecommendationsCard({ analysis }: { analysis: AnalysisResult | null }) {
  if (!analysis) {
    return (
      <section className="report-panel">
        <div className="report-panel__header">
          <h2>Recommendations</h2>
        </div>
        <div className="report-panel__body">
          <p className="muted">
            Recommendations appear after an analysis has been generated. No clinical action is
            inferred from a recording that was not analysed.
          </p>
          <p className="screening-disclaimer">{DISCLAIMER}</p>
        </div>
      </section>
    )
  }

  const quality = getQuality(analysis)
  const rhythm = getRhythm(analysis)
  const abnormality = getAbnormality(analysis)
  const pvc = getBeatSection(analysis, 'pvc')
  const pac = getBeatSection(analysis, 'pac')
  const assessment = overallAssessment(analysis, analysis.status)
  const advice = analysis.advice

  const actions: string[] = []
  const qualityUnusable = assessment.label === 'Insufficient usable signal'
  const detected = assessment.label === 'Abnormality patterns detected'

  if (!qualityAssessmentEnabled(analysis)) {
    actions.push('Experimental results only. Repeat with quality assessment enabled before clinical interpretation.')
  } else if (qualityUnusable) {
    actions.push(
      'Repeat the recording with stable electrode contact and minimal movement before relying on automatic interpretation.',
    )
  } else if (detected) {
    actions.push('Arrange clinical review of the flagged screening finding(s).')
    if (rhythm?.status === 'afib') {
      actions.push(
        'A 12-lead ECG or ambulatory rhythm monitoring is the appropriate next step for a possible atrial fibrillation pattern.',
      )
    }
    if (abnormality?.status === 'positive') {
      actions.push(
        'Confirm electrode placement and lead calibration before interpreting the morphology pattern.',
      )
    }
    if ((pvc?.count ?? 0) > 0 || (pac?.count ?? 0) > 0) {
      actions.push('Review the ectopic beat burden in the clinical context of the patient.')
    }
  } else if (assessment.label === 'Limited assessment') {
    actions.push(
      'Interpret only the completed model sections; repeat the recording or analysis when the missing models or usable signal are available.',
    )
  } else {
    actions.push(
      'No screening action is indicated by these models. Continue routine clinical care and repeat the ECG if symptoms develop.',
    )
  }

  if (advice?.red_flags && advice.red_flags.length > 0) {
    actions.push(
      `Seek urgent care for ${advice.red_flags
        .map((flag) => flag.replace(/\.$/, '').toLowerCase())
        .slice(0, 3)
        .join(', ')}.`,
    )
  }

  if (qualityAssessmentEnabled(analysis) && quality && (quality.excluded_regions?.length ?? 0) > 0 && !qualityUnusable) {
    actions.push(
      'Findings apply only to the accepted signal intervals shown in the quality timeline.',
    )
  }

  const summary = assessment.detail

  return (
    <section className="report-panel">
      <div className="report-panel__header">
        <div>
          <h2>Recommendations</h2>
          <p>{assessment.label}</p>
        </div>
      </div>
      <div className="report-panel__body">
        {summary && <p className="recommendation-summary">{summary}</p>}

        <ul className="recommendation-list">
          {actions.map((action) => (
            <li key={action}>{action}</li>
          ))}
        </ul>

        {(analysis.limitations ?? []).length > 0 && (
          <details className="recommendation-limitations">
            <summary>Screening limitations</summary>
            <ul>
              {analysis.limitations.map((limitation) => (
                <li key={limitation}>{limitation}</li>
              ))}
            </ul>
          </details>
        )}

        <p className="screening-disclaimer">{advice?.disclaimer || DISCLAIMER}</p>
      </div>
    </section>
  )
}
