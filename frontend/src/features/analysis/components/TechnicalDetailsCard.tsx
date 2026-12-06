import type { ReactNode } from 'react'

import { formatDateTime } from '@/shared/lib/format'
import { getModels } from '@/shared/lib/analysis'
import type {
  AbnormalityWindow,
  AnalysisResult,
  QualityWindow,
  RhythmWindow,
} from '@/shared/types'

import { formatDecimal, formatProbability } from './analysisDisplay'

const WINDOW_LIMIT = 24

function WindowRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <li>
      <code>{label}</code>
      <span>{children}</span>
    </li>
  )
}

function AbnormalityWindowRow({ window }: { window: AbnormalityWindow }) {
  const probabilities = Object.entries(window.probabilities ?? {})
  return (
    <WindowRow label={`${window.start_seconds.toFixed(0)}–${window.end_seconds.toFixed(0)} s`}>
      {probabilities.length > 0
        ? probabilities
            .map(([code, value]) => `${code} ${formatProbability(value)}`)
            .join(' · ')
        : 'no probabilities stored'}
    </WindowRow>
  )
}

function RhythmWindowRow({ window }: { window: RhythmWindow }) {
  return (
    <WindowRow label={`${window.start_seconds.toFixed(0)}–${window.end_seconds.toFixed(0)} s`}>
      AFib {formatProbability(window.afib_probability)} · threshold{' '}
      {formatProbability(window.threshold)} · {window.positive ? 'positive' : 'negative'}
    </WindowRow>
  )
}

function QualityWindowRow({ window }: { window: QualityWindow }) {
  return (
    <WindowRow label={`${window.start_seconds.toFixed(0)}–${window.end_seconds.toFixed(0)} s`}>
      noise {formatDecimal(window.noise_probability ?? window.noise_score, 4)} · quality{' '}
      {formatDecimal(window.quality_score, 3)} · {window.clean ? 'clean' : 'excluded'}
    </WindowRow>
  )
}

/**
 * Collapsible audit view: window counts, thresholds, per-window probabilities
 * and the exact model versions/checksums behind the visible summary.
 */
export function TechnicalDetailsCard({ analysis }: { analysis: AnalysisResult | null }) {
  if (!analysis) {
    return (
      <details className="analysis-box analysis-details">
        <summary>Technical details</summary>
        <div className="analysis-box__body">
          <p className="ai-ml__meta">
            No analysis is stored, so there are no windows, thresholds or model versions to show.
          </p>
        </div>
      </details>
    )
  }

  const quality = analysis.signal?.quality
  const abnormality = analysis.abnormality
  const rhythm = analysis.rhythm
  const models = getModels(analysis)
  const recording = analysis.recording
  const abnormalityWindows = abnormality?.windows ?? []
  const rhythmWindows = rhythm?.windows ?? []
  const qualityWindows = quality?.windows ?? []
  const classEntries = Object.entries(abnormality?.classes ?? {})

  return (
    <details className="analysis-box analysis-details">
      <summary>
        Technical details
        <span className="analysis-details__hint">
          windows · thresholds · model versions
        </span>
      </summary>
      <div className="analysis-box__body">
        <div className="tech-grid">
          <div>
            <span>Schema version</span>
            <strong>{analysis.schema_version || '—'}</strong>
          </div>
          <div>
            <span>Pipeline version</span>
            <strong>{analysis.pipeline_version || '—'}</strong>
          </div>
          <div>
            <span>Analysis version</span>
            <strong>v{analysis.analysis_version}</strong>
          </div>
          <div>
            <span>Analyzed at</span>
            <strong>{formatDateTime(analysis.analyzed_at)}</strong>
          </div>
          <div>
            <span>Analysis duration</span>
            <strong>
              {analysis.analysis_duration_seconds != null
                ? formatDecimal(analysis.analysis_duration_seconds, 2, ' s')
                : '—'}
            </strong>
          </div>
          <div>
            <span>Recording source</span>
            <strong>{recording?.input_source ?? '—'}</strong>
          </div>
          <div>
            <span>Sample rate</span>
            <strong>
              {recording?.sample_rate_hz != null
                ? `${recording.sample_rate_hz} Hz`
                : analysis.signal?.sample_rate_hz != null
                  ? `${analysis.signal.sample_rate_hz} Hz`
                  : '—'}
            </strong>
          </div>
          <div>
            <span>Recording duration</span>
            <strong>
              {recording?.duration_seconds != null
                ? formatDecimal(recording.duration_seconds, 1, ' s')
                : '—'}
            </strong>
          </div>
          <div>
            <span>Windows scored</span>
            <strong>
              quality {qualityWindows.length} · morphology {abnormalityWindows.length} · rhythm{' '}
              {rhythmWindows.length}
            </strong>
          </div>
          <div>
            <span>Beats</span>
            <strong>
              {analysis.beats?.detected_beats ?? analysis.measurements?.beats_detected ?? '—'}{' '}
              detected ·{' '}
              {analysis.beats?.analyzed_beats ??
                analysis.measurements?.beats_analyzed ??
                '—'}{' '}
              analyzed
            </strong>
          </div>
        </div>

        {classEntries.length > 0 && (
          <>
            <span className="analysis-section-label">Per-class thresholds</span>
            <ul className="window-list">
              {classEntries.map(([code, entry]) => (
                <li key={code}>
                  <code>{code}</code>
                  <span>
                    threshold {formatProbability(entry.threshold)} ·{' '}
                    {entry.windows_positive}/{entry.windows_total} windows above ·{' '}
                    {entry.positive ? 'positive' : 'negative'}
                  </span>
                </li>
              ))}
            </ul>
          </>
        )}

        {abnormalityWindows.length > 0 && (
          <>
            <span className="analysis-section-label">
              Morphology windows (mean of {abnormalityWindows.length})
            </span>
            <ul className="window-list">
              {abnormalityWindows.slice(0, WINDOW_LIMIT).map((window) => (
                <AbnormalityWindowRow
                  key={`${window.start_seconds}-${window.end_seconds}`}
                  window={window}
                />
              ))}
            </ul>
            {abnormalityWindows.length > WINDOW_LIMIT && (
              <p className="ai-ml__meta">
                +{abnormalityWindows.length - WINDOW_LIMIT} more windows
              </p>
            )}
          </>
        )}

        {rhythmWindows.length > 0 && (
          <>
            <span className="analysis-section-label">Rhythm windows</span>
            <ul className="window-list">
              {rhythmWindows.slice(0, WINDOW_LIMIT).map((window) => (
                <RhythmWindowRow
                  key={`${window.start_seconds}-${window.end_seconds}`}
                  window={window}
                />
              ))}
            </ul>
            {rhythmWindows.length > WINDOW_LIMIT && (
              <p className="ai-ml__meta">
                +{rhythmWindows.length - WINDOW_LIMIT} more windows
              </p>
            )}
          </>
        )}

        {qualityWindows.length > 0 && (
          <>
            <span className="analysis-section-label">Signal-quality windows</span>
            <ul className="window-list">
              {qualityWindows.slice(0, WINDOW_LIMIT).map((window) => (
                <QualityWindowRow
                  key={`${window.start_seconds}-${window.end_seconds}`}
                  window={window}
                />
              ))}
            </ul>
            {qualityWindows.length > WINDOW_LIMIT && (
              <p className="ai-ml__meta">
                +{qualityWindows.length - WINDOW_LIMIT} more windows
              </p>
            )}
          </>
        )}

        <span className="analysis-section-label">Model artifacts and preprocessing</span>
        {models.length === 0 ? (
          <p className="ai-ml__meta">No model metadata was stored for this analysis.</p>
        ) : (
          <div className="table-scroll">
            <table className="data-table tech-models">
              <thead>
                <tr>
                  <th scope="col">Model</th>
                  <th scope="col">Input</th>
                  <th scope="col">Window</th>
                  <th scope="col">Threshold</th>
                  <th scope="col">Preprocessing</th>
                  <th scope="col">Availability</th>
                  <th scope="col">Artifact hash</th>
                </tr>
              </thead>
              <tbody>
                {models.map((model, index) => {
                  const perClass = Object.entries(model.thresholds ?? {})
                  const threshold =
                    perClass.length > 0
                      ? perClass
                          .map(([name, value]) => `${name} ${formatProbability(value)}`)
                          .join(' · ')
                      : model.threshold != null
                        ? formatProbability(model.threshold)
                        : model.role === 'rhythm'
                          ? formatProbability(rhythm?.windows?.[0]?.threshold ?? null)
                          : 'per artifact config'
                  return (
                    <tr key={model.id ?? model.role ?? `${model.name}-${index}`}>
                      <th scope="row">
                        {model.name ?? '—'}
                        {model.version ? ` v${model.version}` : ''}
                        <span className="tech-models__role">
                          {model.role ?? model.id ?? 'model'}
                          {model.architecture ? ` · ${model.architecture}` : ''}
                        </span>
                      </th>
                      <td>{model.sampling_rate_hz != null ? `${model.sampling_rate_hz} Hz` : '—'}</td>
                      <td>{model.window_seconds != null ? `${model.window_seconds} s` : '—'}</td>
                      <td>{threshold}</td>
                      <td>{model.preprocessing_confidence ?? '—'}</td>
                      <td>
                        <span
                          className={`tech-models__availability${
                            model.available ? ' is-available' : ' is-unavailable'
                          }`}
                        >
                          {model.available ? 'Available' : 'Unavailable'}
                        </span>
                        {!model.available && model.reason ? (
                          <span className="tech-models__reason">{model.reason}</span>
                        ) : null}
                      </td>
                      <td className="mono tech-models__hash">{model.sha256 ?? 'none'}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}

        {analysis.unavailable_models && analysis.unavailable_models.length > 0 && (
          <>
            <span className="analysis-section-label">Unavailable models</span>
            <ul className="analysis-notes">
              {analysis.unavailable_models.map((model) => (
                <li key={`${model.role}-${model.id ?? ''}`}>
                  {model.role.toUpperCase()}: {model.reason || 'unavailable'}
                </li>
              ))}
            </ul>
          </>
        )}

        {analysis.warnings && analysis.warnings.length > 0 && (
          <>
            <span className="analysis-section-label">Analysis execution warnings</span>
            <ul className="analysis-notes">
              {analysis.warnings.map((warning) => (
                <li key={warning}>{warning}</li>
              ))}
            </ul>
          </>
        )}

        {analysis.quality_limitations && analysis.quality_limitations.length > 0 && (
          <>
            <span className="analysis-section-label">Quality limitations</span>
            <ul className="analysis-notes">
              {analysis.quality_limitations.map((limitation) => (
                <li key={limitation}>{limitation}</li>
              ))}
            </ul>
          </>
        )}

        {analysis.conflicts && analysis.conflicts.length > 0 && (
          <>
            <span className="analysis-section-label">Detected conflicts</span>
            <ul className="analysis-notes">
              {analysis.conflicts.map((conflict) => (
                <li key={conflict}>{conflict}</li>
              ))}
            </ul>
          </>
        )}

        <p className="ai-ml__meta">
          These values are diagnostic detail for the screening result, not a diagnosis. The full
          contract is <code>unified-analysis/v1</code>.
        </p>
      </div>
    </details>
  )
}
