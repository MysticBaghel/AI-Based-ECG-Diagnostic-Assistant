import { SessionBadge } from '@/shared/ui'
import { Icon } from '@/shared/icons/Icon'
import { formatDateTime } from '@/shared/lib/format'
import type { AnalysisResult, Session } from '@/shared/types'

import { formatDecimal } from './analysisDisplay'

function simulationLabel(analysis: AnalysisResult | null): string | null {
  const simulation = analysis?.simulation
  if (!simulation) return null
  const label = typeof simulation.label === 'string' ? simulation.label : null
  const kind = typeof simulation.kind === 'string' ? simulation.kind : 'simulation'
  return label ? `${kind.toUpperCase()} · ${label}` : kind.toUpperCase()
}

/**
 * Report masthead: who/what the recording belongs to, when it was recorded and
 * at what acquisition rate, plus the two actions that belong at the top of a
 * report (download the PDF, re-run the analysis).
 */
export function AnalysisHeader({
  session,
  analysis,
  busy,
  showGateToggle,
  applyQualityGate,
  onGateChange,
  onDownload,
  onRerun,
}: {
  session: Session
  analysis: AnalysisResult | null
  busy: 'analyse' | 'report' | 'regenerate' | null
  /** Only simulation/CSV research recordings may disable the gate. */
  showGateToggle: boolean
  applyQualityGate: boolean
  onGateChange: (value: boolean) => void
  onDownload: () => void
  onRerun: () => void
}) {
  const active = session.status === 'active'
  const duration =
    analysis?.recording?.duration_seconds ?? session.duration_seconds ?? null
  const rate = analysis?.signal?.sample_rate_hz ?? session.sample_rate_hz
  const simulation = simulationLabel(analysis)
  const isSimulated = Boolean(analysis?.simulation)

  return (
    <header className="report-header">
      <div className="report-header__top">
        <div>
          <span className="report-header__eyebrow">PulseTrace ECG · Screening report</span>
          <h1>ECG Analysis Report</h1>
          <div className="report-header__ident">
            {isSimulated ? (
              <span className="report-header__badge">Simulation</span>
            ) : null}
            <span>
              {session.patient_name || 'Unnamed patient'}
              {session.patient_code ? ` · ${session.patient_code}` : ''}
            </span>
            {simulation && <span className="muted">({simulation})</span>}
          </div>
        </div>
        <div className="report-header__actions">
          <SessionBadge status={session.status} />
          {showGateToggle && (
            <label
              className="gate-toggle"
              title="Signal quality assessment is mandatory for clinical screening. It can be disabled only for simulation or experimental recordings."
            >
              <input
                type="checkbox"
                checked={applyQualityGate}
                onChange={(event) => onGateChange(event.target.checked)}
                disabled={busy !== null || active}
              />
              <span className="gate-toggle__track" aria-hidden="true">
                <span className="gate-toggle__thumb" />
              </span>
              <span>Enable Signal Quality Assessment</span>
            </label>
          )}
          {analysis?.analysis_mode === 'research_ungated' && (
            <span className="research-pill">Experimental</span>
          )}
          <button
            type="button"
            className="button button--primary"
            onClick={onDownload}
            disabled={active || busy !== null}
          >
            <Icon name="download" size={15} />
            {busy === 'report' ? 'Preparing…' : 'Download PDF'}
          </button>
          <button
            type="button"
            className="button button--ghost"
            onClick={onRerun}
            disabled={active || busy !== null || session.analysis_status === 'pending'}
          >
            <Icon name="refresh" size={15} />
            {busy === 'analyse' ? 'Analysing…' : 'Re-run Analysis'}
          </button>
        </div>
      </div>

      <dl className="report-header__meta">
        <div>
          <dt>Recording date and time</dt>
          <dd>{formatDateTime(session.start_time)}</dd>
        </div>
        <div>
          <dt>Recording duration</dt>
          <dd>{duration != null ? formatDecimal(duration, 1, ' s') : '—'}</dd>
        </div>
        <div>
          <dt>Acquisition frequency</dt>
          <dd>{rate != null ? `${rate} Hz` : '—'}</dd>
        </div>
        <div>
          <dt>Session</dt>
          <dd className="mono">{session.id.slice(0, 8)}</dd>
        </div>
      </dl>
    </header>
  )
}
