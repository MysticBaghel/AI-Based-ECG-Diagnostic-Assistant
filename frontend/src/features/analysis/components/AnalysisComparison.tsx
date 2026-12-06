import type {
  AnalysisComparison,
  AnalysisMode,
  RecordingEvaluation,
} from '@/shared/types'

import { ConfusionMatrix } from './ConfusionMatrix'
import { formatDecimal, formatPercentage, formatProbability } from './analysisDisplay'

const MODE_LABEL: Record<AnalysisMode, string> = {
  clinical: 'Gated (clinical)',
  research_ungated: 'Ungated (research)',
}

const MODEL_LABEL: Record<string, string> = {
  afib: 'AFib',
  rhythm: 'AFib',
  quality: 'Signal quality',
  pvc: 'PVC',
  pac: 'PAC',
  ptbxl: 'Morphology',
}

const EVALUATION_ORDER = ['afib', 'quality', 'pvc', 'pac', 'ptbxl'] as const
const MODE_ORDER: AnalysisMode[] = ['clinical', 'research_ungated']

function yesNo(value: boolean | null | undefined): string {
  if (value == null) return 'not available'
  return value ? 'Yes' : 'No'
}

function rhythmStatus(value: string | null | undefined): string {
  switch ((value ?? '').toLowerCase()) {
    case 'afib':
      return 'Detected'
    case 'non_af':
      return 'Not detected'
    case 'insufficient_data':
      return 'Insufficient usable signal'
    case 'unavailable':
      return 'Model unavailable'
    case 'limited':
      return 'Inconclusive'
    default:
      return value || 'Not available'
  }
}

function beatCount(count: number | null | undefined, status?: string | null): string {
  if (count == null) {
    return (status ?? '').toLowerCase() === 'unavailable'
      ? 'Model unavailable'
      : 'Not available'
  }
  return String(count)
}

function morphologyStatus(
  status: string | null | undefined,
  categories: string[] | undefined,
): string {
  if ((status ?? '').toLowerCase() === 'positive') {
    return categories?.length ? `Detected: ${categories.join(', ')}` : 'Detected'
  }
  if ((status ?? '').toLowerCase() === 'negative') return 'Not detected'
  if ((status ?? '').toLowerCase() === 'limited') return 'Inconclusive'
  if ((status ?? '').toLowerCase() === 'unavailable') return 'Model unavailable'
  return 'Not available'
}

function EvaluationRows({
  evaluation,
  showQuality,
}: {
  evaluation: RecordingEvaluation
  showQuality: boolean
}) {
  if (!evaluation.available) {
    return (
      <p className="muted small">
        {evaluation.reason || 'Recording-specific evaluation unavailable.'}
      </p>
    )
  }

  const entries = EVALUATION_ORDER.flatMap((key) => {
    if (!showQuality && key === 'quality') return []
    const result = evaluation.models?.[key]
    return result ? [[key, result] as const] : []
  })

  return (
    <>
      {entries.map(([key, result]) => {
        const label = MODEL_LABEL[key] ?? key
        if (!result.available) {
          return (
            <p className="muted small" key={key}>
              <strong>{label}:</strong>{' '}
              {result.reason || 'not evaluated for this recording.'}
            </p>
          )
        }
        if (result.matrix) {
          return (
            <div key={key}>
              <ConfusionMatrix
                matrix={result.matrix}
                labels={['Negative', 'Positive']}
                dataset={result.unit}
                sampleCount={result.sample_count}
                title={`${label} · recording`}
              />
              {result.excluded_positive_seconds != null &&
                result.excluded_positive_seconds > 0 && (
                  <p className="model-eval__notice">
                    {result.excluded_positive_seconds.toFixed(1)} s of annotated
                    positive time was outside the analysed regions and is not
                    counted as true negatives.
                  </p>
                )}
            </div>
          )
        }
        if (result.per_class) {
          return (
            <div className="table-scroll" key={key}>
              <table className="data-table">
                <caption>{label} one-vs-rest, this recording</caption>
                <thead>
                  <tr>
                    <th scope="col">Class</th>
                    <th scope="col">n</th>
                    <th scope="col">TN/FP/FN/TP</th>
                    <th scope="col">Sensitivity</th>
                    <th scope="col">Specificity</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(result.per_class).map(([name, values]) => (
                    <tr key={name}>
                      <th scope="row">{name}</th>
                      <td>{values.sample_count}</td>
                      <td>
                        {values.matrix[0][0]}/{values.matrix[0][1]}/{values.matrix[1][0]}/
                        {values.matrix[1][1]}
                      </td>
                      <td>
                        {values.metrics.sensitivity == null
                          ? '—'
                          : `${(values.metrics.sensitivity * 100).toFixed(1)}%`}
                      </td>
                      <td>
                        {values.metrics.specificity == null
                          ? '—'
                          : `${(values.metrics.specificity * 100).toFixed(1)}%`}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        }
        return null
      })}
    </>
  )
}

/**
 * Side-by-side view of the two analysis modes for one recording.
 *
 * Both columns are stored runs of the same production pipeline. The quality
 * model runs in both modes; in research mode its classifications are reported
 * but not applied.
 */
export function AnalysisComparison({
  comparison,
  showQuality = true,
}: {
  comparison: AnalysisComparison
  showQuality?: boolean
}) {
  if (!comparison.available) return null

  const modes = MODE_ORDER.filter(
    (mode) =>
      comparison.quality?.[mode] != null ||
      comparison.predictions?.[mode] != null,
  )
  if (modes.length < 2) return null

  const qualityAssessed = (mode: AnalysisMode) =>
    comparison.quality?.[mode]?.assessed !== false

  const qualityRows = showQuality ? [
    {
      label: 'Gate applied',
      value: (mode: AnalysisMode) => yesNo(comparison.quality?.[mode]?.gate_applied),
    },
    {
      label: 'Usable signal',
      value: (mode: AnalysisMode) =>
        `${formatDecimal(
          comparison.quality?.[mode]?.usable_seconds,
          1,
          ' s',
        )} · ${formatPercentage(comparison.quality?.[mode]?.usable_percentage)}`,
    },
    {
      label: 'Quality-classified clean',
      value: (mode: AnalysisMode) =>
        qualityAssessed(mode)
          ? formatPercentage(comparison.quality?.[mode]?.diagnostic_usable_percentage)
          : 'Not assessed',
    },
    {
      label: 'Excluded by gate',
      value: (mode: AnalysisMode) =>
        qualityAssessed(mode)
          ? formatDecimal(comparison.quality?.[mode]?.excluded_seconds, 1, ' s')
          : 'Not assessed',
    },
    {
      label: 'Quality windows noisy',
      value: (mode: AnalysisMode) =>
        qualityAssessed(mode)
          ? `${comparison.quality?.[mode]?.noisy_windows ?? 0} / ${
              comparison.quality?.[mode]?.quality_windows ?? 0
            }`
          : 'Not assessed',
    },
    {
      label: 'Diagnostic noisy time',
      value: (mode: AnalysisMode) =>
        qualityAssessed(mode)
          ? formatDecimal(
              comparison.quality?.[mode]?.diagnostic_noisy_seconds,
              1,
              ' s',
            )
          : 'Not assessed',
    },
  ] : []

  const predictionRows = [
    {
      label: 'AFib',
      value: (mode: AnalysisMode) => {
        const prediction = comparison.predictions?.[mode]
        const status = rhythmStatus(prediction?.rhythm_status)
        return prediction?.coverage_limited ? `${status} (limited coverage)` : status
      },
    },
    {
      label: 'AFib score',
      value: (mode: AnalysisMode) =>
        formatProbability(comparison.predictions?.[mode]?.afib_probability),
    },
    {
      label: 'PVC beats',
      value: (mode: AnalysisMode) =>
        beatCount(
          comparison.predictions?.[mode]?.pvc_count,
          comparison.predictions?.[mode]?.pvc_status,
        ),
    },
    {
      label: 'PAC beats',
      value: (mode: AnalysisMode) =>
        beatCount(
          comparison.predictions?.[mode]?.pac_count,
          comparison.predictions?.[mode]?.pac_status,
        ),
    },
    {
      label: 'Morphology',
      value: (mode: AnalysisMode) =>
        morphologyStatus(
          comparison.predictions?.[mode]?.abnormality_status,
          comparison.predictions?.[mode]?.positive_categories,
        ),
    },
  ]

  const evaluations = comparison.recording_evaluation ?? {}
  const hasEvaluation = modes.some((mode) => evaluations[mode] != null)

  return (
    <section className="report-panel comparison">
      <div className="report-panel__header">
        <div>
          <h2>Gated vs ungated comparison</h2>
          <p>
            Two stored runs of the same models. Quality gating is clinical-only;
            research mode analyses the complete recording.
          </p>
        </div>
      </div>
      <div className="report-panel__body">
        <div className="table-scroll">
          <table className="comparison__table">
            <thead>
              <tr>
                <th scope="col">Measure</th>
                {modes.map((mode) => (
                  <th scope="col" key={mode}>
                    {MODE_LABEL[mode]}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {[...qualityRows, ...predictionRows].map((row) => (
                <tr key={row.label}>
                  <th scope="row">{row.label}</th>
                  {modes.map((mode) => (
                    <td key={mode}>{row.value(mode)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {hasEvaluation && (
          <details className="comparison__evaluation">
            <summary>Recording-specific evaluation, both modes</summary>
            {modes.map((mode) => {
              const evaluation = evaluations[mode]
              if (!evaluation) return null
              return (
                <div className="comparison__evaluation-mode" key={mode}>
                  <h3>{MODE_LABEL[mode]}</h3>
                  <EvaluationRows
                    evaluation={evaluation}
                    showQuality={showQuality}
                  />
                </div>
              )
            })}
          </details>
        )}

        {comparison.notes && comparison.notes.length > 0 && (
          <ul className="analysis-notes comparison__notes">
            {comparison.notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        )}
      </div>
    </section>
  )
}
