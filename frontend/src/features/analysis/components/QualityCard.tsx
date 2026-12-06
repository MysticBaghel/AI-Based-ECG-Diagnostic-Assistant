import { getQuality } from '@/shared/lib/analysis'
import { Badge } from '@/shared/ui'
import type { AnalysisResult } from '@/shared/types'

import { QualityTimeline } from './QualityTimeline'
import { qualityAssessmentEnabled } from './reportStatus'
import { formatDecimal, formatPercentage, formatRegion } from './analysisDisplay'

const STATUS_LABEL: Record<string, string> = {
  good: 'Good',
  fair: 'Fair',
  poor: 'Poor',
  unusable: 'Unusable',
  unavailable: 'Unavailable',
  unknown: 'Unknown',
}

function qualityTone(
  status: string,
  usable: boolean,
): 'ok' | 'info' | 'warn' | 'bad' | 'neutral' {
  if (!usable) return status === 'unavailable' ? 'neutral' : 'bad'
  switch (status) {
    case 'good':
      return 'ok'
    case 'fair':
      return 'info'
    case 'poor':
      return 'warn'
    default:
      return 'neutral'
  }
}

/**
 * Recording quality overview: accepted/excluded time on one horizontal bar,
 * then the durations and the concrete exclusion reasons. Per-window noise
 * scores stay in Technical details.
 */
export function QualityCard({ analysis }: { analysis: AnalysisResult | null }) {
  const quality = getQuality(analysis)

  if (!quality) {
    return (
      <section className="report-panel">
        <div className="report-panel__header">
          <div>
            <h2>Signal Quality</h2>
            <p>Which parts of the recording were accepted for model analysis.</p>
          </div>
        </div>
        <div className="report-panel__body">
          <div className="ai-unavailable">
            <strong>Signal quality unavailable.</strong> No quality section was stored for this
            analysis, so usable regions and excluded windows are not known.
          </div>
        </div>
      </section>
    )
  }

  const assessed =
    qualityAssessmentEnabled(analysis) &&
    quality.assessed !== false &&
    quality.status !== 'not_assessed'
  const status = (quality.status ?? quality.level ?? 'unknown').toLowerCase()
  const usable = quality.usable !== false
  const gateApplied = quality.gate_applied !== false
  const label = STATUS_LABEL[status] ?? status
  const excluded = gateApplied
    ? quality.excluded_regions ?? []
    : quality.diagnostic_excluded_regions ?? []
  const usableRegions = quality.usable_regions ?? []
  const model = quality.model
  const totalSeconds =
    analysis?.recording?.duration_seconds ?? analysis?.signal.duration_seconds ?? 0
  const analysedSeconds =
    analysis?.recording?.analyzed_seconds ?? quality.usable_seconds ?? 0

  if (!assessed) {
    return (
      <section className="report-panel">
        <div className="report-panel__header">
          <div>
            <h2>Signal Quality</h2>
            <p>Signal quality assessment was disabled for this experimental run.</p>
          </div>
          <div className="report-panel__status">
            <Badge tone="neutral" dot={false}>
              Not assessed
            </Badge>
          </div>
        </div>
        <div className="report-panel__body">
          <div className="ai-unavailable">
            <strong>Signal quality was not assessed.</strong> The quality model was
            not run and no quality percentage or excluded interval is reported.
            Results in this view are experimental and not suitable for clinical
            interpretation.
          </div>
          <div className="quality-coverage">
            <span>Analysis coverage</span>
            <strong>
              {formatDecimal(analysedSeconds, 1)} s of{' '}
              {formatDecimal(totalSeconds, 1)} s
              {totalSeconds > 0
                ? ` (${formatPercentage((analysedSeconds / totalSeconds) * 100)})`
                : ''}
            </strong>
          </div>
          <p className="report-panel__footnote">
            All four screening models analysed the complete recording. No signal
            quality timeline or excluded intervals are shown because the quality
            assessment did not run.
          </p>
        </div>
      </section>
    )
  }

  const usableSummary =
    quality.usable_seconds != null
      ? `${formatDecimal(quality.usable_seconds, 1)} s${
          quality.usable_percentage != null
            ? ` · ${formatPercentage(quality.usable_percentage)}`
            : ''
        }`
      : 'not available'

  return (
    <section className="report-panel">
      <div className="report-panel__header">
        <div>
          <h2>Signal Quality</h2>
          <p>Which parts of the recording were accepted for model analysis.</p>
        </div>
        <div className="report-panel__status">
          <Badge tone={qualityTone(status, usable)} dot={false}>
            {label}
          </Badge>
          <span>{usableSummary}</span>
        </div>
      </div>
      <div className="report-panel__body">
        <QualityTimeline
          totalSeconds={totalSeconds}
          usableRegions={usableRegions}
          excludedRegions={excluded}
          usableSeconds={quality.usable_seconds}
          diagnostic={!gateApplied}
        />

        {!gateApplied && (
          <div className="quality-callout ai-unavailable">
            <strong>Signal Quality Gate disabled (research mode).</strong> The
            quality model classified the shaded intervals as noisy
            {quality.diagnostic_usable_percentage != null
              ? ` (${formatPercentage(quality.diagnostic_usable_percentage)} of quality windows classified clean)`
              : ''}
            , but all signal was analysed. These classifications were reported,
            not applied.
          </div>
        )}

        {!usable && (
          <div className="ai-unavailable quality-callout">
            <strong>This signal is not usable for automatic interpretation.</strong> Beats and
            rhythm were not scored outside the usable regions, so a missing finding here is not a
            clean result.
          </div>
        )}

        {excluded.length > 0 && (
          <details className="quality-exclusions" open={!usable || !gateApplied}>
            <summary>
              {gateApplied ? 'Excluded intervals' : 'Quality model classified as noisy (not applied)'}{' '}
              <span>({excluded.length})</span>
            </summary>
            <ul className="region-list">
              {excluded.map((region) => (
                <li key={`${region.start_seconds}-${region.end_seconds}`}>
                  <code>{formatRegion(region)}</code>
                  <span>{region.reason || 'classified as noisy by the quality model'}</span>
                </li>
              ))}
            </ul>
          </details>
        )}

        {(quality.reasons ?? []).length > 0 && (
          <ul className="analysis-notes quality-notes">
            {(quality.reasons ?? []).map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        )}

        <p className="report-panel__footnote">
          {model ? (
            <>
              <span>{model.name ?? 'Quality model'}</span>
              {model.version ? ` v${model.version}` : ''} ·{' '}
              {model.available ? 'available' : model.reason || 'unavailable'}
            </>
          ) : (
            'No quality-model metadata was stored for this analysis.'
          )}
          {quality.source === 'dsp' ? ' · deterministic DSP fallback' : ''}
          {!gateApplied
            ? ' · research mode: quality classifications reported but not applied.'
            : ''}
        </p>
      </div>
    </section>
  )
}
