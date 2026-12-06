import { useState } from 'react'
import { Link } from 'react-router-dom'

import { reportsApi } from '@/features/reports/api'
import { elapsedSeconds, formatDateTime, formatDuration } from '@/shared/lib/format'
import { Icon } from '@/shared/icons/Icon'
import { Badge, EmptyState, Spinner, type Tone } from '@/shared/ui'
import type { Session } from '@/shared/types'

function statusMeta(session: Session): { tone: Tone; label: string } {
  if (session.status === 'active') return { tone: 'info', label: 'Recording' }

  switch (session.analysis_status) {
    case 'completed':
      return { tone: 'ok', label: 'Analysed' }
    case 'pending':
      return { tone: 'info', label: 'Analysing' }
    case 'partial':
      return { tone: 'warn', label: 'Partially analysed' }
    case 'insufficient_quality':
      return { tone: 'warn', label: 'Insufficient signal' }
    case 'unusable':
      return { tone: 'warn', label: 'Signal unusable' }
    case 'failed':
      return { tone: 'bad', label: 'Failed' }
    case 'unavailable':
      return { tone: 'warn', label: 'Unavailable' }
    default:
      return { tone: 'neutral', label: 'Not analysed' }
  }
}

export function RecentRecordingsCard({
  sessions,
  loading,
  onReportError,
}: {
  sessions: Session[]
  loading: boolean
  onReportError: (message: string | null) => void
}) {
  const [downloading, setDownloading] = useState<string | null>(null)

  async function download(session: Session) {
    setDownloading(session.id)
    onReportError(null)
    try {
      const reports = await reportsApi.all(session.id)
      const latest = reports[0]
      if (!latest) throw new Error('No PDF report is available for this recording yet.')
      await reportsApi.download(latest)
    } catch (caught) {
      onReportError(
        caught instanceof Error ? caught.message : 'Could not download the report.',
      )
    } finally {
      setDownloading(null)
    }
  }

  return (
    <section className="panel">
      <div className="panel__header">
        <div>
          <h2>Recent Recordings</h2>
        </div>
        <div className="panel__actions">
          <Link to="/monitor" className="link-arrow">
            View All
            <Icon name="arrow-right" size={14} />
          </Link>
        </div>
      </div>

      {loading ? (
        <Spinner label="Loading recordings…" />
      ) : sessions.length === 0 ? (
        <EmptyState
          icon="pulse"
          title="No ECG recordings yet"
          description="Select a patient, start a recording and the latest ECG will appear here."
        />
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Patient</th>
                <th>Date &amp; Time</th>
                <th>Duration</th>
                <th>Status</th>
                <th>Report</th>
              </tr>
            </thead>
            <tbody>
              {sessions.map((session) => {
                const status = statusMeta(session)
                return (
                  <tr key={session.id}>
                    <td>
                      <Link to={`/patients/${session.patient}`} className="table__primary">
                        {session.patient_name}
                      </Link>
                    </td>
                    <td>{formatDateTime(session.start_time)}</td>
                    <td>{formatDuration(elapsedSeconds(session.start_time, session.end_time))}</td>
                    <td>
                      <Badge tone={status.tone}>{status.label}</Badge>
                    </td>
                    <td>
                      {session.report_count > 0 ? (
                        <button
                          type="button"
                          className="button button--ghost button--sm"
                          onClick={() => void download(session)}
                          disabled={downloading === session.id}
                        >
                          <Icon name="file-text" size={14} />
                          {downloading === session.id ? 'Preparing…' : 'PDF'}
                        </button>
                      ) : (
                        <span className="muted small">—</span>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
