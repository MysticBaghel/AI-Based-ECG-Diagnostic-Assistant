import { Icon } from '@/shared/icons/Icon'
import { getRhythm } from '@/shared/lib/analysis'
import { Badge, type Tone } from '@/shared/ui'
import type { AnalysisResult } from '@/shared/types'

import { rhythmFindingState } from './reportStatus'
import { formatPercentage, formatProbability, formatRegion } from './analysisDisplay'

const NON_AF_NOTE =
  'A NON_AF result does not exclude other abnormalities: the rhythm model only screens for atrial fibrillation.'

function rhythmMeta(status: string): {
  label: string
  headline: string
  tone: Tone
} {
  switch (status) {
    case 'afib':
      return {
        label: 'AFib pattern',
        headline: 'Atrial fibrillation pattern flagged',
        tone: 'warn',
      }
    case 'non_af':
      return {
        label: 'No AFib pattern',
        headline: 'No atrial fibrillation pattern detected',
        tone: 'ok',
      }
    case 'insufficient_data':
      return {
        label: 'Insufficient data',
        headline: 'Not enough usable signal for the rhythm model',
        tone: 'info',
      }
    case 'unavailable':
      return {
        label: 'Unavailable',
        headline: 'Rhythm model unavailable',
        tone: 'neutral',
      }
    default:
      return {
        label: status || 'Unknown',
        headline: 'Rhythm result unavailable',
        tone: 'neutral',
      }
  }
}

/**
 * Model 2: AFib screening over 30 s windows. "No AFib pattern" is scoped to the
 * rhythm model only and never overrides the morphology or ectopy cards.
 */
export function RhythmCard({ analysis }: { analysis: AnalysisResult | null }) {
  const rhythm = getRhythm(analysis)

  if (!rhythm) {
    return (
      <section className="analysis-box">
        <h3>Rhythm (AFib)</h3>
        <div className="analysis-box__body">
          <div className="ai-unavailable">
            <strong>Rhythm result unavailable.</strong> This stored analysis has no rhythm
            section, so atrial fibrillation was not assessed.
          </div>
        </div>
      </section>
    )
  }

  const status = (rhythm.status ?? 'unavailable').toLowerCase()
  const meta = analysis && rhythmFindingState(analysis).label === 'Inconclusive'
    ? { label: 'Inconclusive', headline: 'AFib cannot be excluded with limited coverage', tone: 'info' as const }
    : rhythmMeta(status)
  const available = rhythm.available
  const regions = rhythm.regions ?? []
  const model = rhythm.model
  const flaggedPct = rhythm.flagged_percentage_of_analyzed
  const probability = rhythm.afib_probability
  const visibleRegions = regions.slice(0, 6)

  return (
    <section className="analysis-box">
      <h3>Rhythm (AFib)</h3>
      <div className="analysis-box__body">
        <div className="analysis-status">
          <Badge tone={meta.tone} dot={false}>
            {meta.label}
          </Badge>
          <span className="analysis-status__meta">
            {model?.name ?? 'Rhythm model'}
            {model?.version ? ` v${model.version}` : ''}
          </span>
        </div>

        <strong className="rhythm-headline">{meta.headline}</strong>

        {!available && (
          <div className="ai-unavailable" style={{ marginTop: '0.5rem' }}>
            <strong>No rhythm inference was stored.</strong>{' '}
            {rhythm.reason || 'The rhythm model did not run for this recording.'} This is not a
            negative result.
          </div>
        )}

        {available && status === 'insufficient_data' && (
          <div className="ai-unavailable" style={{ marginTop: '0.5rem' }}>
            <strong>Not enough usable signal.</strong>{' '}
            {rhythm.reason || 'The recording is shorter than the rhythm window.'} AFib was not
            assessed, which is not the same as a negative result.
          </div>
        )}

        <div className="mini-metrics" style={{ marginTop: '0.55rem' }}>
          <div className="mini-metric">
            <Icon name="heart" size={14} />
            AFib model score
            <strong>{formatProbability(probability)}</strong>
          </div>
          <div className="mini-metric">
            <Icon name="clock" size={14} />
            Time flagged
            <strong>
              {flaggedPct != null ? formatPercentage(flaggedPct) : '—'}
              {rhythm.flagged_seconds != null
                ? ` · ${rhythm.flagged_seconds.toFixed(0)} s`
                : ''}
            </strong>
          </div>
          <div className="mini-metric">
            <Icon name="layers" size={14} />
            AFib regions
            <strong>{regions.length > 0 ? String(regions.length) : '0'}</strong>
          </div>
        </div>

        {probability != null && (
          <span className="pattern-prob__track" aria-hidden>
            <span
              className={`pattern-prob__fill${status === 'afib' ? ' pattern-prob__fill--positive' : ''}`}
              style={{ width: `${Math.max(0, Math.min(100, probability * 100))}%` }}
            />
          </span>
        )}

        {visibleRegions.length > 0 && (
          <>
            <span className="analysis-section-label">Flagged intervals</span>
            <ul className="region-list">
              {visibleRegions.map((region) => (
                <li key={`${region.start_seconds}-${region.end_seconds}`}>
                  <code>{formatRegion(region)}</code>
                  <span>{status === 'afib' ? 'AFib-positive' : 'flagged'}</span>
                </li>
              ))}
              {regions.length > visibleRegions.length && (
                <li>
                  <code>+{regions.length - visibleRegions.length} more</code>
                  <span>see technical details</span>
                </li>
              )}
            </ul>
          </>
        )}

        <p className="rhythm-note">{rhythm.note || NON_AF_NOTE}</p>

        <p className="ai-ml__meta">
          {model
            ? `${model.name ?? 'Rhythm model'}${
                model.version ? ` v${model.version}` : ''
              } · ${model.available ? 'available' : model.reason || 'unavailable'}`
            : 'No rhythm-model metadata was stored for this analysis.'}
        </p>
      </div>
    </section>
  )
}
