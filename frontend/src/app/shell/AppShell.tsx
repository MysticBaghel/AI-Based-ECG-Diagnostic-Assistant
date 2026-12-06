import { Suspense } from 'react'
import { Outlet, useLocation } from 'react-router-dom'

import { useAuth } from '@/features/auth/useAuth'
import { Spinner } from '@/shared/ui'
import { Sidebar } from './Sidebar'
import { Topbar } from './Topbar'

export function AppShell() {
  const { user } = useAuth()
  const location = useLocation()

  if (!user) return null

  return (
    <div className="shell">
      <Sidebar pathname={location.pathname} />

      <div className="shell__main">
        <Topbar pathname={location.pathname} />

        <main className="content">
          <Suspense fallback={<Spinner label="Loading page…" />}>
            <Outlet />
          </Suspense>
        </main>

        <footer className="footer">
          <span>AI-Based ECG Diagnostic Assistant</span>
          <span>
            Patient registry · DSP · optional AI · PDF{' '}
            <span className="footer__muted">not for clinical use</span>
          </span>
        </footer>
      </div>
    </div>
  )
}
