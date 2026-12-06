import { Icon } from '@/shared/icons/Icon'
import { Badge } from '@/shared/ui'
import type { AnalysisResult, AnalysisState } from '@/shared/types'

import { overallAssessment } from './reportStatus'

const ICONS = {
  ok: 'check',
  warn: 'alert',
  bad: 'alert',
  info: 'spark',
  neutral: 'file-text',
} as const

/**
 * The one overall assessment at the top of the report. It intentionally says
 * only what the whole analysis supports: a partial run never becomes a negative
 * result, and an unusable recording is never described as normal.
 */
export function AnalysisSummaryCard({
  analysis,
  status,
}: {
  analysis: AnalysisResult | null
  status: AnalysisState
}) {
  const assessment = overallAssessment(analysis, status)

  return (
    <section className={`report-summary report-summary--${assessment.tone}`}>
      <div className="report-summary__icon" aria-hidden="true">
        <Icon name={ICONS[assessment.tone]} size={20} />
      </div>
      <div className="report-summary__content">
        <div className="report-summary__head">
          <span className="report-summary__eyebrow">Overall assessment</span>
          <Badge tone={assessment.tone} dot={false}>
            {assessment.tone === 'ok'
              ? 'Screening clear'
              : assessment.tone === 'warn'
                ? 'Review advised'
                : assessment.tone === 'bad'
                  ? 'Limited by signal'
                  : 'Incomplete'}
          </Badge>
        </div>
        <h2>{assessment.label}</h2>
        <p>{assessment.detail}</p>
      </div>
    </section>
  )
}
