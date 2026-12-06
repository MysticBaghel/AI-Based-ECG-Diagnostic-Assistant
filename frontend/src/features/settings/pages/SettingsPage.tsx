import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'

import {
  defaultTelemetryBase,
  setTelemetryBase,
  telemetryBase,
} from '@/shared/api/config'
import { healthApi } from '@/shared/api/health'
import { useResource } from '@/shared/api/useResource'
import { Icon, type IconName } from '@/shared/icons/Icon'
import {
  Badge,
  ErrorBanner,
  Notice,
  PageHeader,
  SectionCard,
} from '@/shared/ui'

type Tab = 'integrations' | 'devices' | 'application'

const TABS: { id: Tab; label: string; icon: IconName }[] = [
  { id: 'integrations', label: 'Integrations', icon: 'link' },
  { id: 'devices', label: 'Devices', icon: 'devices' },
  { id: 'application', label: 'Application', icon: 'settings' },
]

const LIMITATIONS = [
  'Screening aid, not a standalone medical diagnosis.',
  'AI classification is experimental and unavailable unless a validated model is configured.',
  'Simulator ECG is synthetic or replayed research data; a successful simulator run does not prove diagnostic accuracy.',
  "All authenticated operators share the clinic's patient registry. Multi-clinic tenancy is not implemented.",
  'Django Admin remains available for technical account administration, but is not the operator interface.',
]

export function SettingsPage() {
  const health = useResource(
    'settings-health',
    async () => {
      const [django, fastapi] = await Promise.allSettled([healthApi.django(), healthApi.telemetry()])
      return {
        django: django.status === 'fulfilled' ? django.value : null,
        fastapi: fastapi.status === 'fulfilled' ? fastapi.value : null,
      }
    },
    { pollMs: 30_000 },
  )

  const [tab, setTab] = useState<Tab>('integrations')
  const [baseUrl, setBaseUrl] = useState(telemetryBase())
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)

  function saveBaseUrl(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    try {
      if (!baseUrl.trim()) throw new Error('Enter a telemetry base URL or reset to default.')
      setTelemetryBase(baseUrl)
      setError(null)
      setSaved(true)
      window.setTimeout(() => window.location.reload(), 250)
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Could not save the setting.')
    }
  }

  function resetBaseUrl() {
    setTelemetryBase(null)
    setBaseUrl(defaultTelemetryBase())
    setSaved(true)
    window.setTimeout(() => window.location.reload(), 250)
  }

  const djangoConnected = Boolean(health.data?.django)
  const fastapiConnected = Boolean(health.data?.fastapi)
  const analysis = health.data?.fastapi?.analysis
  const modelReady = Boolean(analysis?.inference_available)

  return (
    <>
      <PageHeader
        title="Settings"
        description="Configure API connections, devices and application preferences."
      />

      {(health.error || error) && (
        <ErrorBanner
          message={health.error ?? error ?? ''}
          onRetry={() => {
            health.refresh()
            setError(null)
          }}
        />
      )}

      <nav className="settings-tabs" role="tablist" aria-label="Settings sections">
        {TABS.map((item) => (
          <button
            key={item.id}
            type="button"
            role="tab"
            aria-selected={tab === item.id}
            className={`settings-tab${tab === item.id ? ' settings-tab--active' : ''}`}
            onClick={() => setTab(item.id)}
          >
            <Icon name={item.icon} size={16} />
            {item.label}
          </button>
        ))}
      </nav>

      {tab === 'integrations' && (
        <>
          <div className="settings-grid">
            <SectionCard
              icon="link"
              title="API Connections"
              subtitle="Connect to external services for telemetry and AI analysis."
            >
              <div className="connection-list">
                <div className="connection-row">
                  <div>
                    <strong>Django API</strong>
                    <span>Backend and patient management</span>
                  </div>
                  <Badge tone={djangoConnected ? 'ok' : 'bad'}>
                    {djangoConnected ? 'Connected' : 'Disconnected'}
                  </Badge>
                </div>
                <div className="connection-row">
                  <div>
                    <strong>FastAPI Telemetry</strong>
                    <span>ECG data and DSP processing</span>
                  </div>
                  <Badge tone={fastapiConnected ? 'ok' : 'bad'}>
                    {fastapiConnected ? 'Connected' : 'Disconnected'}
                  </Badge>
                </div>
              </div>

              <form className="settings-form" onSubmit={saveBaseUrl}>
                <label className="field">
                  <span>Telemetry API Base URL</span>
                  <input
                    value={baseUrl}
                    onChange={(event) => {
                      setBaseUrl(event.target.value)
                      setSaved(false)
                    }}
                    placeholder="/telemetry"
                  />
                </label>
                <div className="settings-form__actions">
                  <button type="submit" className="button button--primary button--sm">
                    Save Changes
                  </button>
                  <button
                    type="button"
                    className="button button--ghost button--sm"
                    onClick={resetBaseUrl}
                  >
                    Reset
                  </button>
                  {saved && <span className="muted small">Saved. Reloading…</span>}
                </div>
              </form>
            </SectionCard>

            <SectionCard
              icon="layers"
              title="AI Model"
              subtitle="Model for ECG analysis and classification."
            >
              <Notice tone={modelReady ? 'ok' : 'warn'} icon={modelReady ? 'check' : 'alert'}>
                <strong>{modelReady ? 'Model Ready' : 'Model Unavailable'}</strong>
                <span>
                  {modelReady
                    ? 'Trained CNN model loaded and available for analysis.'
                    : analysis?.inference_reason || 'No trained ECG model is configured.'}
                </span>
              </Notice>

              <div className="kv-list">
                <div>
                  <span>Model Type</span>
                  <strong>CNN (ECG Classification)</strong>
                </div>
                <div>
                  <span>Input</span>
                  <strong>ECG (single-lead)</strong>
                </div>
                <div>
                  <span>Output</span>
                  <strong>Arrhythmia / Rhythm class</strong>
                </div>
                <div>
                  <span>Status</span>
                  <Badge tone={modelReady ? 'ok' : 'bad'}>
                    {modelReady ? 'Ready' : 'Unavailable'}
                  </Badge>
                </div>
              </div>
            </SectionCard>
          </div>

          <Notice tone="warn" icon="alert">
            <strong>Notes</strong>
            <ul className="notes-list">
              <li>Ensure API services are running before recording or analysis.</li>
              <li>AI classification is available only when a trained model is loaded.</li>
              <li>The simulator sends synthetic data for testing and UI flow validation.</li>
            </ul>
          </Notice>
        </>
      )}

      {tab === 'devices' && (
        <div className="settings-grid">
          <SectionCard
            icon="devices"
            title="Devices and simulator"
            subtitle="Recordings use one ingestion contract."
          >
            <p className="small muted">
              Register an ESP32 + AD8232 or a simulator device, then copy its token. The live
              monitor shows the session id to use.
            </p>
            <div className="button-row">
              <Link to="/devices" className="button button--primary button--sm">
                <Icon name="devices" size={14} />
                Manage devices
              </Link>
              <Link to="/patients" className="button button--ghost button--sm">
                <Icon name="users" size={14} />
                Patients
              </Link>
            </div>
            <pre className="code-block">
              <code>{`python -m simulator --session-id <SESSION_ID> \\
  --device-token <DEVICE_TOKEN> --ecg --duration 60`}</code>
            </pre>
            <p className="small muted">
              The simulator sends the same payloads as the ESP32. It is synthetic or replayed
              research data, not proof of diagnostic accuracy.
            </p>
          </SectionCard>

          <SectionCard
            icon="activity"
            title="Signal and analysis"
            subtitle="What is available on this installation."
          >
            <div className="kv-list">
              <div>
                <span>Deterministic DSP</span>
                <strong>{analysis ? 'Available' : 'Waiting for FastAPI'}</strong>
              </div>
              <div>
                <span>ML classifier</span>
                <strong>{modelReady ? 'Trained CNN loaded' : 'Not configured'}</strong>
              </div>
              <div>
                <span>AI advisor</span>
                <strong>
                  {analysis?.advisor_available
                    ? analysis.advisor_provider
                    : 'Unavailable'}
                </strong>
              </div>
            </div>
          </SectionCard>
        </div>
      )}

      {tab === 'application' && (
        <div className="settings-grid">
          <SectionCard
            icon="settings"
            title="Application"
            subtitle="Operator account and runtime configuration."
          >
            <div className="kv-list">
              <div>
                <span>Role</span>
                <strong>Operator</strong>
              </div>
              <div>
                <span>Django API</span>
                <strong className="mono">{import.meta.env.VITE_API_BASE_URL ?? '/api'}</strong>
              </div>
              <div>
                <span>FastAPI telemetry</span>
                <strong className="mono">{telemetryBase()}</strong>
              </div>
              <div>
                <span>Application</span>
                <strong>PulseTrace ECG</strong>
              </div>
            </div>
          </SectionCard>

          <SectionCard
            icon="shield"
            title="Limitations"
            subtitle="Read before relying on any output."
          >
            <ul className="finding-list">
              {LIMITATIONS.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </SectionCard>
        </div>
      )}
    </>
  )
}
