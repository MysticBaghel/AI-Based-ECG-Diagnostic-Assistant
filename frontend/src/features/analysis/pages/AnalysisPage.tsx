import { useMemo, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'

import { ApiError } from '@/shared/api/http'
import { analysisApi } from '@/features/analysis/api'
import { reportsApi } from '@/features/reports/api'
import type { AnalysisResult, ReportMeta, Session } from '@/shared/types'
import { EmptyState, ErrorBanner, Notice, Spinner } from '@/shared/ui'
import {
  useChunkIndex,
  useChunkWindow,
  useReports,
} from '@/features/analysis/hooks/useAnalysisData'
import { useSession } from '@/features/sessions/hooks/useSessions'
import { buildEcgSeries } from '@/shared/lib/ecg'
import { isLegacyAnalysis } from '@/shared/lib/analysis'
import { qualityAssessmentEnabled } from '../components/reportStatus'
import type { EcgChartMarker, EcgChartRegion } from '@/shared/charts/ecgOverlays'
import { AIResultsCard } from '../components/AIResultsCard'
import { AnalysisComparison } from '../components/AnalysisComparison'
import { AnalysisHeader } from '../components/AnalysisHeader'
import { AnalysisSummaryCard } from '../components/AnalysisSummaryCard'
import { MeasurementsCard } from '../components/MeasurementsCard'
import { ModelEvaluation } from '../components/ModelEvaluation'
import { QualityCard } from '../components/QualityCard'
import { RecommendationsCard } from '../components/RecommendationsCard'
import { ReportHistoryCard } from '../components/ReportHistoryCard'
import { ScreeningFindings } from '../components/ScreeningFindings'
import { TechnicalDetailsCard } from '../components/TechnicalDetailsCard'
import { WaveformPanel } from '../components/WaveformPanel'

export function AnalysisPage() {
  const { sessionId } = useParams<{ sessionId: string }>()
  const queryClient = useQueryClient()
  const session = useSession(sessionId, 3_000)
  const reports = useReports(sessionId, session.data?.status !== 'active')
  const index = useChunkIndex(sessionId)
  const [start, setStart] = useState(0)
  const [size] = useState(12)
  const [busy, setBusy] = useState<'analyse' | 'report' | 'regenerate' | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  // Simulation/research recordings default to clinical gating. The toggle is
  // shown only for those recordings; clinical device recordings always gate.
  const [gateOverride, setGateOverride] = useState<{
    sessionId: string | undefined
    value: boolean
  } | null>(null)

  const chunks = useMemo(() => index.data?.chunks ?? [], [index.data])
  const maxStart = Math.max(0, chunks.length - size)
  const safeStart = Math.min(start, maxStart)
  const selected = useMemo(
    () => chunks.slice(safeStart, safeStart + size),
    [chunks, safeStart, size],
  )
  const selectedIndexes = useMemo(
    () => selected.map((chunk) => chunk.chunk_index),
    [selected],
  )
  const window = useChunkWindow(sessionId, selectedIndexes)
  const series = useMemo(() => buildEcgSeries(window.data ?? []), [window.data])

  // Derived from the stored snapshot before the early returns so the waveform
  // annotation hooks below always run in the same order.
  const analysis = useMemo<AnalysisResult | null>(() => {
    const result = session.data?.analysis?.result
    if (!result || !('session_id' in (result as object))) return null
    return result as AnalysisResult
  }, [session.data])

  // Analysis timestamps are seconds from the start of the whole recording. The
  // chart's x axis starts at the first sample of the *selected* window, so the
  // annotations must be shifted by the window's offset.
  const markerOffsetSeconds = useMemo(() => {
    if (chunks.length === 0 || selected.length === 0) return 0
    const originMs = Math.min(
      ...selected.map((chunk) => Date.parse(chunk.start_time)).filter(Number.isFinite),
    )
    const recordingStartMs = Math.min(
      ...chunks.map((chunk) => Date.parse(chunk.start_time)).filter(Number.isFinite),
    )
    if (!Number.isFinite(originMs) || !Number.isFinite(recordingStartMs)) return 0
    return (originMs - recordingStartMs) / 1000
  }, [chunks, selected])

  const markers = useMemo<EcgChartMarker[]>(() => {
    const timeline = analysis?.beats?.timeline ?? []
    const viewEnd = series.durationSeconds + 1
    if (timeline.length === 0 || viewEnd <= 0) return []

    const result: EcgChartMarker[] = []
    for (const beat of timeline) {
      if (!Number.isFinite(beat.seconds)) continue
      const seconds = beat.seconds - markerOffsetSeconds
      if (seconds < -0.5 || seconds > viewEnd) continue
      result.push({
        seconds,
        kind: 'rpeak',
        label: `R-peak ${beat.seconds.toFixed(2)} s`,
      })
      if (beat.classification === 'pvc') {
        result.push({ seconds, kind: 'pvc', label: `PVC beat ${beat.beat_index}` })
      } else if (beat.classification === 'pac') {
        result.push({ seconds, kind: 'pac', label: `PAC beat ${beat.beat_index}` })
      } else if (beat.classification === 'ambiguous') {
        result.push({
          seconds,
          kind: 'ambiguous',
          label: `Ambiguous beat ${beat.beat_index}`,
        })
      }
    }
    return result
  }, [analysis, markerOffsetSeconds, series.durationSeconds])

  const regions = useMemo<EcgChartRegion[]>(() => {
    if (!analysis) return []
    const result: EcgChartRegion[] = []
    for (const region of analysis.rhythm?.regions ?? []) {
      if (!Number.isFinite(region.start_seconds) || !Number.isFinite(region.end_seconds)) {
        continue
      }
      result.push({
        startSeconds: region.start_seconds - markerOffsetSeconds,
        endSeconds: region.end_seconds - markerOffsetSeconds,
        kind: 'afib',
        label: 'AFib-positive region',
      })
    }
    for (const region of (qualityAssessmentEnabled(analysis) ? analysis.signal?.quality?.excluded_regions : []) ?? []) {
      if (!Number.isFinite(region.start_seconds) || !Number.isFinite(region.end_seconds)) {
        continue
      }
      result.push({
        startSeconds: region.start_seconds - markerOffsetSeconds,
        endSeconds: region.end_seconds - markerOffsetSeconds,
        kind: 'excluded',
        label: region.reason || 'Excluded signal',
      })
    }
    return result
  }, [analysis, markerOffsetSeconds])

  if (!sessionId) {
    return (
      <EmptyState
        title="No recording selected"
        description="Open a session from Reports or a patient profile."
      />
    )
  }

  if (session.loading) return <Spinner label="Loading recording…" />
  if (session.error) return <ErrorBanner message={session.error} onRetry={session.refresh} />
  if (!session.data) return null

  const current = session.data
  const active = current.status === 'active'
  const reportList = reports.data ?? []
  const analysisError = current.analysis?.error ?? ''
  const gateOverrideForSession =
    gateOverride && gateOverride.sessionId === sessionId
      ? gateOverride.value
      : null
  const applyQualityGate =
    gateOverrideForSession ??
    analysis?.analysis_mode !== 'research_ungated'
  const legacy = isLegacyAnalysis(analysis)
  const researchRecording = Boolean(
    analysis?.simulation ||
      (analysis?.recording?.input_source &&
        analysis.recording.input_source !== 'device') ||
      /simulat|research/i.test(current.device_name ?? ''),
  )
  const researchModeActive = analysis?.analysis_mode === 'research_ungated'

  async function runAnalysis(selectedMode = applyQualityGate) {
    setBusy('analyse')
    setActionError(null)
    try {
      const result = await analysisApi.run(current.id, { applyQualityGate: researchRecording ? selectedMode : true })
      await queryClient.cancelQueries({ queryKey: [`session:${current.id}`] })
      queryClient.setQueryData<Session>([`session:${current.id}`], (old) => old ? {
        ...old,
        analysis_status: result.status as Session['analysis_status'],
        analysis: { ...old.analysis, status: result.status as NonNullable<Session['analysis']>['status'], result: result.result, error: result.error, model_version: old.analysis?.model_version ?? '', analyzed_at: result.result?.analyzed_at ?? null, updated_at: new Date().toISOString() },
      } : old)
      await queryClient.refetchQueries({ queryKey: [`session:${current.id}`] })
      if (result.status === 'failed') {
        setActionError(result.error || 'Analysis failed. The compute service may be down.')
      }
      reports.refresh()
    } catch (caught) {
      setActionError(caught instanceof ApiError ? caught.message : 'Could not run the analysis.')
    } finally {
      setGateOverride(null)
      setBusy(null)
    }
  }

  async function ensureReport(regenerate: boolean): Promise<ReportMeta> {
    const result = await reportsApi.generate(current.id, regenerate)
    reports.refresh()
    session.refresh()
    return result
  }

  async function downloadLatest() {
    setBusy('report')
    setActionError(null)
    try {
      const report = await ensureReport(false)
      await reportsApi.download(report)
    } catch (caught) {
      setActionError(caught instanceof ApiError ? caught.message : 'Could not download the report.')
    } finally {
      setBusy(null)
    }
  }

  async function regenerateReport() {
    setBusy('regenerate')
    setActionError(null)
    try {
      const report = await ensureReport(true)
      await reportsApi.download(report)
    } catch (caught) {
      setActionError(caught instanceof ApiError ? caught.message : 'Could not regenerate the report.')
    } finally {
      setBusy(null)
    }
  }

  async function download(report: ReportMeta) {
    setActionError(null)
    try {
      await reportsApi.download(report)
    } catch (caught) {
      setActionError(caught instanceof ApiError ? caught.message : 'Could not download the report.')
    }
  }

  return (
    <>
      <AnalysisHeader
        session={current}
        analysis={analysis}
        busy={busy}
        showGateToggle={researchRecording}
        applyQualityGate={applyQualityGate}
        onGateChange={(value) => {
          setGateOverride({ sessionId, value })
          void runAnalysis(value)
        }}
        onDownload={() => void downloadLatest()}
        onRerun={() => void runAnalysis()}
      />

      {researchModeActive && (
        <div className="research-banner" role="status">
          <strong>Experimental Mode — Signal Quality Assessment Disabled.</strong>
          <span>
            The signal quality model was not run. All four screening models analysed
            the complete recording. These results are experimental and not suitable
            for clinical interpretation.
          </span>
        </div>
      )}

      {actionError && <ErrorBanner message={actionError} />}
      {(index.error || window.error) && (
        <ErrorBanner
          message={index.error ?? window.error ?? ''}
          onRetry={() => {
            index.refresh()
            window.refresh()
          }}
        />
      )}
      {active && (
        <Notice tone="warn" icon="alert">
          This recording is still active. Stop it in the{' '}
          <Link to={`/monitor/${current.id}`}>live monitor</Link> before analysing or generating a
          report.
        </Notice>
      )}
      {current.analysis?.error && current.analysis_status === 'failed' && (
        <ErrorBanner
          message={`Analysis failed: ${current.analysis.error}`}
          onRetry={() => void runAnalysis()}
        />
      )}

      {!active &&
        !analysis &&
        current.analysis_status !== 'completed' &&
        current.analysis_status !== 'unusable' &&
        current.analysis_status !== 'partial' &&
        current.analysis_status !== 'insufficient_quality' && (
          <Notice
            tone={
              current.analysis_status === 'failed' ||
              current.analysis_status === 'unavailable'
                ? 'warn'
                : 'info'
            }
            icon={current.analysis_status === 'pending' ? 'clock' : 'spark'}
          >
            <strong>
              {current.analysis_status === 'pending'
                ? 'Analysis is pending.'
                : current.analysis_status === 'failed'
                  ? 'Analysis failed.'
                  : current.analysis_status === 'unavailable'
                    ? 'Analysis service unavailable.'
                    : 'Analysis has not run.'}
            </strong>
            <span>
              {current.analysis_status === 'pending'
                ? 'The compute service is still working on this recording.'
                : current.analysis_status === 'failed'
                  ? analysisError || 'The compute service did not return a result.'
                  : current.analysis_status === 'unavailable'
                    ? analysisError || 'DSP or inference is not available on this deployment.'
                    : 'Run the five-model analysis and advice for this completed recording.'}
            </span>
            {current.analysis_status !== 'pending' && (
              <button
                type="button"
                className="button button--primary button--sm"
                onClick={() => void runAnalysis()}
                disabled={busy !== null}
              >
                {busy === 'analyse' ? 'Analysing…' : 'Run Analysis'}
              </button>
            )}
          </Notice>
        )}

      <AnalysisSummaryCard analysis={analysis} status={current.analysis_status} />
      <MeasurementsCard analysis={analysis} />

      <WaveformPanel
        series={series}
        chunkCount={chunks.length}
        start={safeStart}
        size={size}
        maxStart={maxStart}
        loading={index.loading}
        windowLoading={window.loading}
        windowError={window.error}
        markers={markers}
        regions={regions}
        onRetry={window.refresh}
        onStart={setStart}
      />

      <QualityCard analysis={analysis} />

      {analysis && legacy && <AIResultsCard analysis={analysis} status={current.analysis_status} />}
      {analysis && !legacy && <ScreeningFindings analysis={analysis} />}

      {analysis && !legacy && (
        <ModelEvaluation
          evaluation={analysis.model_evaluation}
          recordingEvaluation={analysis.recording_evaluation}
        />
      )}

      <RecommendationsCard analysis={analysis} />

      {analysis?.comparison && (
        <details className="report-panel">
          <summary>Experimental comparison</summary>
          <AnalysisComparison comparison={analysis.comparison} showQuality={qualityAssessmentEnabled(analysis)} />
        </details>
      )}
      <TechnicalDetailsCard analysis={analysis} />

      <ReportHistoryCard
        reports={reportList}
        loading={reports.loading}
        busy={busy === 'regenerate'}
        onDownload={(report) => void download(report)}
        onRegenerate={() => void regenerateReport()}
      />
    </>
  )
}
