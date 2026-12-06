import { Icon } from '@/shared/icons/Icon'
import { getAbnormality } from '@/shared/lib/analysis'
import { Badge } from '@/shared/ui'
import type { AbnormalityClass, AnalysisResult } from '@/shared/types'

import { formatProbability } from './analysisDisplay'

const CLASS_LABEL: Record<string, string> = {
  NORM: 'Normal morphology pattern',
  MI: 'Myocardial infarction pattern',
  STTC: 'ST/T change pattern',
  CD: 'Conduction disturbance pattern',
  HYP: 'Hypertrophy pattern',
}

function classLabel(code: string): string {
  return CLASS_LABEL[code] ?? `${code} pattern`
}

function ClassRow({
  code,
  entry,
  label,
}: {
  code: string
  entry: AbnormalityClass | undefined
  label?: string
}) {
  const probability = entry?.probability ?? null
  const threshold = entry?.threshold ?? null
  const positive = entry?.positive === true
  const width = probability == null ? 0 : Math.max(0, Math.min(100, probability * 100))
  const thresholdLeft = threshold == null ? null : Math.max(0, Math.min(100, threshold * 100))

  return (
    <div className="pattern-prob">
      <div className="pattern-prob__head">
        <span className="pattern-prob__label">
          {label ?? classLabel(code)} <code>{code}</code>
        </span>
        <span className="pattern-prob__value">{formatProbability(probability)}</span>
      </div>
      <div className="pattern-prob__meter">
        <span className="pattern-prob__track" aria-hidden>
          <span
            className={`pattern-prob__fill${positive ? ' pattern-prob__fill--positive' : ''}`}
            style={{ width: `${width}%` }}
          />
        </span>
        {thresholdLeft != null && (
          <span
            className="pattern-prob__threshold"
            style={{ left: `${thresholdLeft}%` }}
            title={`Decision threshold ${formatProbability(threshold)}`}
            aria-hidden
          />
        )}
      </div>
      <div className="pattern-prob__meta">
        <Badge tone={positive ? 'warn' : 'neutral'} dot={false}>
          {positive ? 'Above threshold' : 'Below threshold'}
        </Badge>
        <span>
          threshold {formatProbability(threshold)}
          {entry
            ? ` · ${entry.windows_positive}/${entry.windows_total} windows`
            : ''}
        </span>
      </div>
    </div>
  )
}

/**
 * Model 1: five multi-label PTB-XL probabilities.
 *
 * Each class is shown with its own threshold and no argmax is implied. NORM is
 * presented separately from the abnormality superclasses, and every number is
 * worded as a screening pattern, never a diagnosis.
 */
export function AbnormalityCard({ analysis }: { analysis: AnalysisResult | null }) {
  const section = getAbnormality(analysis)

  if (!section) {
    return (
      <section className="analysis-box">
        <h3>Abnormality Patterns</h3>
        <div className="analysis-box__body">
          <div className="ai-unavailable">
            <strong>Abnormality patterns unavailable.</strong> This stored analysis has no
            morphology section, so MI/STTC/CD/HYP were not assessed.
          </div>
        </div>
      </section>
    )
  }

  const status = (section.status ?? 'unavailable').toLowerCase()
  const classes = section.classes ?? {}
  const norm = classes.NORM
  const categories = Object.entries(classes).filter(([code]) => code !== 'NORM')
  const positiveCategories = section.positive_categories ?? []
  const normalPattern = section.normal_pattern ?? norm?.positive === true
  const leadWarning = section.lead_warning ?? null
  const model = section.model

  const badge =
    !section.available || status === 'unavailable'
      ? { label: 'Unavailable', tone: 'neutral' as const }
      : status === 'insufficient_data'
        ? { label: 'Insufficient data', tone: 'info' as const }
        : status === 'limited'
          ? { label: 'Inconclusive', tone: 'info' as const }
        : positiveCategories.length > 0
          ? { label: 'Pattern flagged', tone: 'warn' as const }
          : status === 'negative'
            ? { label: 'No pattern above threshold', tone: 'ok' as const }
            : { label: status || 'Unknown', tone: 'neutral' as const }

  return (
    <section className="analysis-box">
      <h3>Abnormality Patterns</h3>
      <div className="analysis-box__body">
        <div className="analysis-status">
          <Badge tone={badge.tone} dot={false}>
            {badge.label}
          </Badge>
          <span className="analysis-status__meta">
            {model?.name ?? 'Morphology model'}
            {section.lead ? ` · lead ${section.lead}` : ''}
          </span>
        </div>

        {(!section.available || status === 'unavailable' || status === 'insufficient_data') && (
          <div className="ai-unavailable">
            <strong>
              {status === 'insufficient_data'
                ? 'Not enough usable signal for morphology scoring.'
                : 'Morphology model unavailable.'}
            </strong>{' '}
            {section.reason || 'No abnormality probabilities were stored.'} This is not a negative
            finding.
          </div>
        )}

        {positiveCategories.length > 0 && (
          <p className="analysis-callout analysis-callout--warn">
            <Icon name="alert" size={14} />
            <span>
              Above-threshold pattern{positiveCategories.length > 1 ? 's' : ''}:{' '}
              {positiveCategories.join(', ')}. These are screening patterns, not confirmed
              diagnoses.
            </span>
          </p>
        )}

        {Object.keys(classes).length === 0 ? (
          <p className="ai-ml__meta" style={{ marginTop: '0.55rem' }}>
            No per-class probabilities were stored for this analysis.
          </p>
        ) : (
          <>
            <span className="analysis-section-label">Normal morphology pattern</span>
            <ClassRow
              code="NORM"
              entry={norm}
              label={normalPattern ? 'Normal morphology pattern (above threshold)' : 'Normal morphology pattern'}
            />
            <p className="ai-ml__meta">
              NORM is scoped to the morphology classes the model learned. It is not proof of
              health and does not exclude a rhythm abnormality such as AFib.
            </p>

            <span className="analysis-section-label">Abnormality categories</span>
            <div className="pattern-list">
              {categories.length === 0 ? (
                <p className="ai-ml__meta">No abnormality categories were stored.</p>
              ) : (
                categories.map(([code, entry]) => (
                  <ClassRow key={code} code={code} entry={entry} />
                ))
              )}
            </div>
          </>
        )}

        {section.lead_status && (
          <p className="ai-ml__meta">
            Lead placement:{' '}
            {section.lead_verified
              ? `verified (${section.lead ?? 'III'})`
              : 'unknown - morphology scores are screening patterns, not reliable clinical findings.'}
            {section.reliability ? ` · reliability ${section.reliability}` : ''}
          </p>
        )}

        {leadWarning && (
          <p className="analysis-callout">
            <Icon name="alert" size={14} />
            <span>{leadWarning}</span>
          </p>
        )}

        <p className="ai-card__disclaimer">
          These probabilities are patterns, not confirmed diagnoses. Every ECG needs a qualified
          clinician's interpretation in the patient's clinical context.
        </p>

        <p className="ai-ml__meta">
          {model
            ? `${model.name ?? 'Morphology model'}${
                model.version ? ` v${model.version}` : ''
              } · ${model.available ? 'available' : model.reason || 'unavailable'}`
            : 'No morphology-model metadata was stored for this analysis.'}
        </p>
      </div>
    </section>
  )
}
