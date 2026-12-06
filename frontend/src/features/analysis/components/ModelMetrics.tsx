import type { EvaluationMetrics } from '@/shared/types'

import { METRIC_LABELS, formatMetric } from './reportStatus'

const ORDER = [
  'accuracy',
  'balanced_accuracy',
  'sensitivity',
  'specificity',
  'precision',
  'f1',
  'auroc',
  'average_precision',
] as const

/**
 * Model performance metrics. Only values actually present in the exported
 * evaluation are rendered: a missing AUROC is not replaced with a value derived
 * from a 2x2 table.
 */
export function ModelMetrics({
  metrics,
  available,
  compact = false,
}: {
  metrics: EvaluationMetrics | null | undefined
  available?: string[]
  compact?: boolean
}) {
  const keys = ORDER.filter((key) => {
    if (!metrics || metrics[key] == null) return false
    return available ? available.includes(key) : true
  })

  if (keys.length === 0) {
    return <p className="muted small">No performance metrics were exported for this model.</p>
  }

  return (
    <dl className={`metric-grid${compact ? ' metric-grid--compact' : ''}`}>
      {keys.map((key) => (
        <div key={key} className="metric-grid__item">
          <dt>{METRIC_LABELS[key]}</dt>
          <dd>{formatMetric(metrics?.[key], key)}</dd>
        </div>
      ))}
    </dl>
  )
}
