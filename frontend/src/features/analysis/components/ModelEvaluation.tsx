import { useState } from 'react'

import type {
  EvaluationModel,
  ModelEvaluationDocument,
  RecordingEvaluation,
} from '@/shared/types'

import { ConfusionMatrix } from './ConfusionMatrix'
import { ModelMetrics } from './ModelMetrics'

const MODEL_ORDER = ['rhythm', 'pvc', 'pac', 'quality', 'ptbxl'] as const

const MODEL_LABELS: Record<string, string> = {
  rhythm: 'AFib classification',
  pvc: 'PVC classification',
  pac: 'PAC classification',
  quality: 'Signal quality',
  ptbxl: 'PTB-XL morphology',
}

const MODEL_DESCRIPTIONS: Record<string, string> = {
  rhythm: 'Binary AFib detection over 30 s rhythm windows.',
  pvc: 'Binary PVC detection on annotated beats.',
  pac: 'Binary PAC detection on annotated beats.',
  quality: 'Binary clean/noisy classification over 10 s windows.',
  ptbxl: 'Multi-label morphology classification; each class is one-vs-rest.',
}

const RECORDING_KEYS: Record<string, string> = {
  rhythm: 'afib',
  afib: 'afib',
  pvc: 'pvc',
  pac: 'pac',
  quality: 'quality',
  ptbxl: 'ptbxl',
}

function binaryLabels(model: EvaluationModel): [string, string] {
  const classes = model.classes ?? []
  if (classes.length === 2) return [classes[0], classes[1]]
  return model.positive_class === 'NOISY' ? ['CLEAN', 'NOISY'] : ['Negative', 'Positive']
}

function HeldOutPanel({ model }: { model: EvaluationModel }) {
  if (model.id === 'ptbxl') {
    const perClass = Object.entries(model.per_class ?? {})
    return (
      <div className="model-eval__panel">
        <div className="model-eval__notice">
          <strong>Confusion matrix unavailable.</strong>
          <span>
            {model.unavailable_reason ||
              'The training archive did not export test predictions, so per-class counts cannot be recovered without inventing them.'}
          </span>
        </div>
        <ModelMetrics metrics={model.metrics} compact />
        {perClass.length > 0 && (
          <div className="table-scroll">
            <table className="data-table model-eval__table">
              <caption>
                One-vs-rest metrics exported for the deployed PTB-XL model
              </caption>
              <thead>
                <tr>
                  <th scope="col">Class</th>
                  <th scope="col">Threshold</th>
                  <th scope="col">AUROC</th>
                  <th scope="col">Avg precision</th>
                  <th scope="col">Sensitivity</th>
                  <th scope="col">Specificity</th>
                </tr>
              </thead>
              <tbody>
                {perClass.map(([name, values]) => (
                  <tr key={name}>
                    <th scope="row">{name}</th>
                    <td>{(values.threshold * 100).toFixed(1)}%</td>
                    <td>{values.auroc == null ? '—' : values.auroc.toFixed(3)}</td>
                    <td>
                      {values.average_precision == null
                        ? '—'
                        : values.average_precision.toFixed(3)}
                    </td>
                    <td>
                      {values.sensitivity == null
                        ? '—'
                        : `${(values.sensitivity * 100).toFixed(1)}%`}
                    </td>
                    <td>
                      {values.specificity == null
                        ? '—'
                        : `${(values.specificity * 100).toFixed(1)}%`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    )
  }

  if (!model.confusion_matrix_available || !model.confusion_matrix) {
    return (
      <div className="model-eval__panel">
        <div className="model-eval__notice">
          <strong>Confusion matrix unavailable.</strong>
          <span>
            {model.unavailable_reason ||
              'The exported evaluation did not include labelled test predictions.'}
          </span>
        </div>
        <ModelMetrics metrics={model.metrics} />
      </div>
    )
  }

  return (
    <div className="model-eval__panel">
      <ConfusionMatrix
        matrix={model.confusion_matrix}
        labels={binaryLabels(model)}
        dataset={model.dataset}
        sampleCount={model.sample_count}
        unit={model.evaluation_unit}
      />
      <ModelMetrics metrics={model.metrics} available={model.available_metrics} />
    </div>
  )
}

function RecordingPanel({
  evaluation,
  modelId,
}: {
  evaluation: RecordingEvaluation
  modelId: string
}) {
  if (!evaluation.available) {
    return (
      <div className="model-eval__notice">
        <strong>Recording-specific evaluation unavailable</strong>
        <span>
          {evaluation.reason ||
            'Recording-specific evaluation unavailable — ground truth annotations required.'}
        </span>
      </div>
    )
  }

  const key = RECORDING_KEYS[modelId] ?? modelId
  const result = evaluation.models?.[key]
  if (!result) {
    return (
      <div className="model-eval__notice">
        <strong>Not evaluated for this recording</strong>
        <span>
          No ground-truth annotations were aligned to this model for the current recording.
        </span>
      </div>
    )
  }
  if (!result.available) {
    return (
      <div className="model-eval__notice">
        <strong>Recording-specific matrix unavailable</strong>
        <span>{result.reason || 'The annotations could not be aligned to this model.'}</span>
      </div>
    )
  }

  if (result.per_class) {
    return (
      <div className="model-eval__panel">
        <div className="table-scroll">
          <table className="data-table model-eval__table">
            <caption>Recording-specific one-vs-rest evaluation</caption>
            <thead>
              <tr>
                <th scope="col">Class</th>
                <th scope="col">Evaluated windows</th>
                <th scope="col">Confusion (TN/FP/FN/TP)</th>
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
        <p className="muted small">
          {result.sample_count ?? 0} aligned evaluation unit(s). This matrix describes this
          recording only and is kept separate from the held-out test performance above.
        </p>
      </div>
    )
  }

  if (!result.matrix) {
    return (
      <div className="model-eval__notice">
        <strong>Recording-specific matrix unavailable</strong>
        <span>{result.reason || 'No confusion counts were produced.'}</span>
      </div>
    )
  }

  return (
    <div className="model-eval__panel">
      <ConfusionMatrix
        matrix={result.matrix}
        labels={modelId === 'rhythm' ? ['NON_AF', 'AFIB'] : modelId === 'pvc' ? ['NON_PVC', 'PVC'] : modelId === 'pac' ? ['NON_PAC', 'PAC'] : modelId === 'quality' ? ['CLEAN', 'NOISY'] : ['Negative', 'Positive']}
        dataset="This recording"
        sampleCount={result.sample_count}
        unit={result.unit}
      />
      <ModelMetrics metrics={result.metrics} />
      <div className="model-eval__counts">
        {result.sample_count != null && (
          <span>{result.sample_count} evaluated unit(s)</span>
        )}
        {result.unevaluated_annotations != null && (
          <span>{result.unevaluated_annotations} annotation(s) unevaluated</span>
        )}
        {result.unmatched_predictions != null && (
          <span>{result.unmatched_predictions} prediction(s) unmatched</span>
        )}
        {result.unevaluated_count != null && (
          <span>{result.unevaluated_count} interval(s) outside annotations</span>
        )}
        {result.excluded_positive_seconds != null &&
          result.excluded_positive_seconds > 0 && (
            <span>
              {result.excluded_positive_seconds.toFixed(1)} s of annotated
              positive time excluded (not counted as true negatives)
            </span>
          )}
      </div>
    </div>
  )
}

/**
 * Collapsible model evaluation. Historical held-out test results and the
 * current recording's annotation-based results are deliberately kept apart.
 */
export function ModelEvaluation({
  evaluation,
  recordingEvaluation,
}: {
  evaluation?: ModelEvaluationDocument | null
  recordingEvaluation?: RecordingEvaluation | null
}) {
  const [selected, setSelected] = useState<string>('rhythm')
  const [view, setView] = useState<'test' | 'recording'>(() =>
    recordingEvaluation?.available ? 'recording' : 'test',
  )

  if (!evaluation?.available && !recordingEvaluation?.available) {
    return (
      <details open className="report-panel report-panel--collapsible">
        <summary>
          <span>Model evaluation — Confusion matrices</span>
          <span className="report-panel__hint">unavailable</span>
        </summary>
        <div className="report-panel__body">
          <p className="muted">
            {evaluation?.reason ||
              'Historical evaluation data is not available on this deployment.'}
          </p>
        </div>
      </details>
    )
  }

  const models = evaluation?.models ?? {}
  const model = models[selected]

  return (
    <details open className="report-panel report-panel--collapsible">
      <summary>
        <span>Model evaluation — Confusion matrices</span>
        <span className="report-panel__hint">
          held-out test results · recording-specific results
        </span>
      </summary>
      <div className="report-panel__body">
        <div className="model-eval__views" role="tablist" aria-label="Evaluation data source">
          <button
            type="button"
            role="tab"
            aria-selected={view === 'test'}
            className={`model-eval__view${view === 'test' ? ' is-active' : ''}`}
            onClick={() => setView('test')}
          >
            Held-out test dataset
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={view === 'recording'}
            className={`model-eval__view${view === 'recording' ? ' is-active' : ''}`}
            onClick={() => setView('recording')}
          >
            This recording
          </button>
        </div>

        <div className="model-eval__selector" role="tablist" aria-label="Model">
          {MODEL_ORDER.map((id) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={selected === id}
              className={`model-eval__tab${selected === id ? ' is-active' : ''}`}
              onClick={() => setSelected(id)}
            >
              {MODEL_LABELS[id]}
            </button>
          ))}
        </div>

        {view === 'recording' && !model && recordingEvaluation ? (
          <RecordingPanel evaluation={recordingEvaluation} modelId={selected} />
        ) : !model ? (
          <p className="muted">
            No evaluation record was stored for this model. A missing record is not a perfect
            score.
          </p>
        ) : (
          <>
            <div className="model-eval__meta">
              <div>
                <span>Model</span>
                <strong>
                  {model.name} v{model.version}
                </strong>
              </div>
              <div>
                <span>Evaluation dataset</span>
                <strong>{model.dataset}</strong>
              </div>
              <div>
                <span>Unit</span>
                <strong>{model.evaluation_unit}</strong>
              </div>
              <div>
                <span>Threshold</span>
                <strong>
                  {model.threshold == null ? 'per class' : `${(model.threshold * 100).toFixed(2)}%`}
                </strong>
              </div>
            </div>
            <p className="model-eval__description">{MODEL_DESCRIPTIONS[model.id]}</p>
            {view === 'test' ? (
              <HeldOutPanel model={model} />
            ) : recordingEvaluation ? (
              <RecordingPanel evaluation={recordingEvaluation} modelId={selected} />
            ) : (
              <div className="model-eval__notice">
                <strong>Recording-specific evaluation unavailable</strong>
                <span>
                  Recording-specific evaluation unavailable — ground truth annotations required.
                </span>
              </div>
            )}
            {model.notes && model.notes.length > 0 && (
              <ul className="model-eval__notes">
                {model.notes.map((note) => (
                  <li key={note}>{note}</li>
                ))}
              </ul>
            )}
          </>
        )}
      </div>
    </details>
  )
}
