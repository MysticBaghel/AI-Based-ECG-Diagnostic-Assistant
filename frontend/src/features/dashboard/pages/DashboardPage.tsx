import { useState } from 'react'

import { usePatients } from '@/features/patients/hooks/usePatients'
import { useSessions } from '@/features/sessions/hooks/useSessions'
import { ErrorBanner, PageHeader, StatCard } from '@/shared/ui'
import { RecentRecordingsCard } from '../components/RecentRecordingsCard'
import { WorkflowCard } from '../components/WorkflowCard'

export function DashboardPage() {
  const sessions = useSessions()
  const patients = usePatients()
  const [reportError, setReportError] = useState<string | null>(null)

  const allSessions = sessions.data ?? []
  const recent = allSessions.slice(0, 5)
  const reportCount = allSessions.reduce((sum, session) => sum + session.report_count, 0)
  const loading = sessions.loading || patients.loading
  const error = sessions.error ?? patients.error

  return (
    <>
      <PageHeader title="Dashboard" description="Record, analyse and view ECG reports." />

      {error && (
        <ErrorBanner
          message={error}
          onRetry={() => {
            sessions.refresh()
            patients.refresh()
          }}
        />
      )}

      {reportError && <ErrorBanner message={reportError} />}

      <WorkflowCard />

      <div className="stats stats--three">
        <StatCard icon="pulse" label="Total Recordings" value={allSessions.length} />
        <StatCard icon="file-text" label="Reports" value={reportCount} />
        <StatCard icon="users" label="Patients" value={patients.data?.length ?? 0} />
      </div>

      <RecentRecordingsCard
        sessions={recent}
        loading={loading}
        onReportError={setReportError}
      />
    </>
  )
}
