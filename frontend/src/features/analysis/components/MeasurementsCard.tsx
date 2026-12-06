import { Icon } from '@/shared/icons/Icon'
import type { AnalysisResult } from '@/shared/types'

import { formatDecimal, formatPercentage } from './analysisDisplay'
import { qualityAssessmentEnabled } from './reportStatus'

function qualityLabel(analysis: AnalysisResult | null): string {
  const quality = analysis?.signal.quality
  if (!quality) return '—'
  const status = quality.status ?? quality.level
  if (!status) return '—'
  if (
    !qualityAssessmentEnabled(analysis) ||
    quality.assessed === false ||
    status === 'not_assessed'
  ) {
    return 'Not assessed'
  }
  const label = `${status.charAt(0).toUpperCase()}${status.slice(1)}`
  return quality.usable_percentage != null
    ? `${label} · ${formatPercentage(quality.usable_percentage, 0)}`
    : label
}

/**
 * Four compact measurements in the default report view. Every secondary
 * measurement lives in the expandable details block.
 */
export function MeasurementsCard({ analysis }: { analysis: AnalysisResult | null }) {
  const measurements = analysis?.measurements
  const recording = analysis?.recording
  const hrMin = measurements?.heart_rate_min_bpm ?? null
  const hrMax = measurements?.heart_rate_max_bpm ?? null
  const hrRange =
    hrMin != null || hrMax != null
      ? `${hrMin != null ? hrMin.toFixed(0) : '—'}–${hrMax != null ? hrMax.toFixed(0) : '—'} bpm`
      : '—'

  const cards = [
    {
      label: 'Heart rate',
      value:
        measurements?.heart_rate_bpm != null
          ? `${measurements.heart_rate_bpm.toFixed(0)} bpm`
          : '—',
      icon: 'heart' as const,
      note: 'Mean over validated beats',
    },
    {
      label: 'RR interval',
      value:
        measurements?.rr_mean_ms != null
          ? `${(measurements.rr_mean_ms / 1000).toFixed(2)} s`
          : '—',
      icon: 'activity' as const,
      note: 'Mean beat-to-beat interval',
    },
    {
      label: 'Signal quality',
      value: qualityLabel(analysis),
      icon: 'layers' as const,
      note: !qualityAssessmentEnabled(analysis) ? 'Experimental analysis' : analysis?.signal.quality.source === 'dsp' ? 'DSP fallback' : 'Quality model gate',
    },
    {
      label: 'Analyzed beats',
      value:
        measurements?.beats_analyzed != null ? String(measurements.beats_analyzed) : '—',
      icon: 'sessions' as const,
      note:
        measurements?.beats_detected != null
          ? `${measurements.beats_detected} detected`
          : 'Beat-level analysis',
    },
  ]

  if (!analysis) {
    return (
      <section className="report-panel">
        <div className="report-panel__header">
          <div>
            <h2>Key measurements</h2>
            <p>Measurements are produced by deterministic signal processing, not by a model.</p>
          </div>
        </div>
        <div className="report-panel__body">
          <p className="muted">No analysis is stored, so no measurement is available.</p>
        </div>
      </section>
    )
  }

  return (
    <section className="report-panel">
      <div className="report-panel__header">
        <div>
          <h2>Key measurements</h2>
          <p>Measurements from the analyzed signal.</p>
        </div>
      </div>
      <div className="measurement-grid">
        {cards.map((card) => (
          <div className="measurement-card" key={card.label}>
            <span className="measurement-card__icon" aria-hidden="true">
              <Icon name={card.icon} size={16} />
            </span>
            <span className="measurement-card__label">{card.label}</span>
            <strong className="measurement-card__value">{card.value}</strong>
            <span className="measurement-card__note">{card.note}</span>
          </div>
        ))}
      </div>

      <details className="measurement-details">
        <summary>Secondary measurements</summary>
        <dl className="measurement-details__grid">
          <div>
            <dt>Heart-rate range</dt>
            <dd>{hrRange}</dd>
          </div>
          <div>
            <dt>RR standard deviation</dt>
            <dd>{formatDecimal(measurements?.rr_std_ms, 0, ' ms')}</dd>
          </div>
          <div>
            <dt>RMSSD</dt>
            <dd>{formatDecimal(measurements?.rmssd_ms, 1, ' ms')}</dd>
          </div>
          <div>
            <dt>pNN50</dt>
            <dd>{formatPercentage(measurements?.pnn50_percent, 1)}</dd>
          </div>
          <div>
            <dt>Beats detected</dt>
            <dd>{measurements?.beats_detected ?? '—'}</dd>
          </div>
          <div>
            <dt>Recording duration</dt>
            <dd>
              {formatDecimal(
                recording?.duration_seconds ?? analysis.signal.duration_seconds,
                1,
                ' s',
              )}
            </dd>
          </div>
          <div>
            <dt>Analyzed duration</dt>
            <dd>{formatDecimal(recording?.analyzed_seconds, 1, ' s')}</dd>
          </div>
          <div>
            <dt>Sampling frequency</dt>
            <dd>
              {analysis.signal.sample_rate_hz != null
                ? `${analysis.signal.sample_rate_hz} Hz`
                : '—'}
            </dd>
          </div>
        </dl>
      </details>
    </section>
  )
}
