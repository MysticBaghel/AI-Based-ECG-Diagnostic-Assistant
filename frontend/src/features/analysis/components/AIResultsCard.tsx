import { isLegacyAnalysis } from '@/shared/lib/analysis'
import { formatDateTime } from '@/shared/lib/format'
import type { AdviceRisk, AnalysisResult, AnalysisState } from '@/shared/types'

const RISK_LABEL: Record<AdviceRisk, string> = {
  low: 'Low concern',
  moderate: 'Clinical review',
  high: 'Urgent review',
  unknown: 'Not determined',
}

function statusMessage(status: AnalysisState): { title: string; text: string } {
  switch (status) {
    case 'pending':
      return {
        title: 'Analysis is pending.',
        text: 'The compute service is still processing this recording. Results will appear here.',
      }
    case 'failed':
      return {
        title: 'Analysis failed.',
        text: 'The compute service did not return a result. Retry the analysis from the summary card.',
      }
    case 'unavailable':
      return {
        title: 'Analysis service unavailable.',
        text: 'DSP or inference is not available on this deployment. No measurement or class has been fabricated.',
      }
    case 'partial':
      return {
        title: 'Analysis partially completed.',
        text: 'At least one model did not run. Only the sections whose models executed can be interpreted.',
      }
    case 'insufficient_quality':
      return {
        title: 'Analysis limited by signal quality.',
        text: 'The recording did not have enough usable signal for the full pipeline, so some models were skipped.',
      }
    case 'completed':
      return {
        title: 'Analysis result missing.',
        text: 'The session reports a completed analysis but no usable result was stored.',
      }
    case 'unusable':
      return {
        title: 'Analysis result unusable.',
        text: 'The signal did not meet the quality threshold, so no rhythm measurement or class was stored.',
      }
    default:
      return {
        title: 'Analysis has not run yet.',
        text: 'Run the analysis to generate the quality, rhythm, morphology, PVC/PAC and advice sections.',
      }
  }
}

function TextList({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) return null
  return (
    <>
      <span className="analysis-section-label">{title}</span>
      <ul className="analysis-notes">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </>
  )
}

/**
 * The advice card. The five model sections now have dedicated cards, so this
 * one only carries the advisory, the flat findings/warnings lists and the
 * quality limitations. Legacy payloads keep rendering (advice + findings) via
 * the same path.
 */
export function AIResultsCard({
  analysis,
  status,
}: {
  analysis: AnalysisResult | null
  status: AnalysisState
}) {
  const advice = analysis?.advice
  const recommendations = advice?.recommendations ?? []
  const redFlags = advice?.red_flags ?? []
  const findings = analysis?.findings ?? []
  const warnings = analysis?.warnings ?? []
  const qualityLimitations = analysis?.quality_limitations ?? []
  const hasLists =
    findings.length > 0 || warnings.length > 0 || qualityLimitations.length > 0

  if (!analysis) {
    const message = statusMessage(status)
    return (
      <section className="analysis-box">
        <h3>AI Analysis &amp; Advice</h3>
        <div className="analysis-box__body">
          <div className="ai-unavailable">
            <strong>{message.title}</strong> {message.text}
          </div>
        </div>
      </section>
    )
  }

  return (
    <section className="analysis-box">
      <h3>AI Analysis &amp; Advice</h3>
      <div className="analysis-box__body">
        {advice?.available ? (
          <div className={`ai-advice ai-advice--${advice.risk_level}`}>
            <div className="ai-advice__head">
              <span className={`ai-risk ai-risk--${advice.risk_level}`}>
                {RISK_LABEL[advice.risk_level] ?? RISK_LABEL.unknown}
              </span>
              <strong>{advice.headline}</strong>
            </div>
            <p className="ai-advice__summary">{advice.summary}</p>

            {recommendations.length > 0 && (
              <>
                <span className="ai-advice__label">Cautious next steps</span>
                <ul className="ai-advice__list">
                  {recommendations.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </>
            )}

            {redFlags.length > 0 && (
              <div className="ai-advice__flags">
                <span className="ai-advice__label">Seek urgent care for</span>
                <ul className="ai-advice__list">
                  {redFlags.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </div>
            )}

            {advice.confidence_note && (
              <p className="ai-advice__note">{advice.confidence_note}</p>
            )}
            <p className="ai-advice__meta">
              {advice.provider} · prompt {advice.prompt_version} ·{' '}
              {formatDateTime(advice.generated_at)}
            </p>
          </div>
        ) : (
          <div className="ai-unavailable">
            <strong>AI advice unavailable.</strong>{' '}
            {advice?.reason || 'No advisory provider produced a response for this recording.'}
          </div>
        )}

        {hasLists ? (
          <div className="ai-findings">
            <TextList title="Findings" items={findings} />
            <TextList title="Warnings" items={warnings} />
            <TextList title="Quality limitations" items={qualityLimitations} />
          </div>
        ) : (
          <p className="ai-ml__meta">
            No findings, warnings or quality limitations were stored with this analysis.
          </p>
        )}

        {isLegacyAnalysis(analysis) && (
          <p className="ai-ml__meta">
            This analysis was stored before the five-model pipeline. Its old single-classifier
            detail is not shown here; run the analysis again to populate the quality, rhythm,
            morphology and PVC/PAC cards.
          </p>
        )}

        <p className="ai-card__disclaimer">
          {advice?.disclaimer ||
            'Automated screening aid, not a medical diagnosis. A qualified clinician must interpret the recording.'}
        </p>
      </div>
    </section>
  )
}
