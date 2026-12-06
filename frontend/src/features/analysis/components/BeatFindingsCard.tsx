import { getBeatSection } from '@/shared/lib/analysis'
import { Badge, type Tone } from '@/shared/ui'
import type { AnalysisResult, BeatEvent, BeatSection } from '@/shared/types'

import { formatBeatTimestamp, formatCount, formatPercentage } from './analysisDisplay'

const EVENT_LIMIT = 12
const AMBIGUOUS_LIMIT = 6

function sectionMeta(section: BeatSection): { label: string; tone: Tone } {
  const status = (section.status ?? 'unavailable').toLowerCase()
  if (!section.available || status === 'unavailable') {
    return { label: 'Unavailable', tone: 'neutral' }
  }
  if (status === 'insufficient_data') return { label: 'Not enough data', tone: 'info' }
  if (status === 'positive' || (section.count ?? 0) > 0) {
    return { label: 'Detected', tone: 'warn' }
  }
  if (status === 'negative') return { label: 'None detected', tone: 'ok' }
  return { label: status || 'Unknown', tone: 'neutral' }
}

function BeatModelSummary({
  label,
  section,
}: {
  label: string
  section: BeatSection | null
}) {
  const meta = section ? sectionMeta(section) : { label: 'Unavailable', tone: 'neutral' as const }
  const count = section?.count ?? null
  const burden = section?.burden_percent ?? null
  const analyzed = section?.analyzed_beats ?? null

  return (
    <div className="beat-model">
      <div className="beat-model__head">
        <span className="analysis-section-label">{label}</span>
        <Badge tone={meta.tone} dot={false}>
          {meta.label}
        </Badge>
      </div>
      <div className="mini-metrics">
        <div className="mini-metric">
          Count
          <strong>{formatCount(count)}</strong>
        </div>
        <div className="mini-metric">
          Burden
          <strong>{burden == null ? 'not available' : formatPercentage(burden)}</strong>
        </div>
        <div className="mini-metric">
          Analyzed beats
          <strong>{formatCount(analyzed)}</strong>
        </div>
      </div>
      {section && (!section.available || section.reason) && (
        <p className="ai-ml__meta">
          {!section.available ? 'Model did not run' : 'Note'}
          {section.reason ? `: ${section.reason}` : '.'}
        </p>
      )}
    </div>
  )
}

type EventRow = { kind: 'PVC' | 'PAC'; event: BeatEvent; probability: number | null }

/**
 * Models 3/4: separate PVC and PAC counts/burdens plus the shared beat timeline
 * comes from `analysis.beats.timeline`.
 *
 * A null count means the model did not run and is rendered as "not available".
 * Ambiguous beats are counted once, in their own bucket, never as PVC or PAC.
 */
export function BeatFindingsCard({
  analysis,
  only,
}: {
  analysis: AnalysisResult | null
  /** Render one model's expanded detail inside the screening findings table. */
  only?: 'pvc' | 'pac'
}) {
  const pvc = only === 'pac' ? null : getBeatSection(analysis, 'pvc')
  const pac = only === 'pvc' ? null : getBeatSection(analysis, 'pac')
  const heading =
    only === 'pvc'
      ? 'PVC beat findings'
      : only === 'pac'
        ? 'PAC beat findings'
        : 'PVC & PAC Beat Findings'

  if (!pvc && !pac) {
    return (
      <section className="analysis-box">
        <h3>PVC &amp; PAC Beat Findings</h3>
        <div className="analysis-box__body">
          <div className="ai-unavailable">
            <strong>Beat-level findings unavailable.</strong> This stored analysis has no PVC or
            PAC section, so ectopic beats were not assessed.
          </div>
        </div>
      </section>
    )
  }

  const ambiguousBeats = analysis?.beats?.ambiguous ?? []
  const ambiguousAvailable =
    pvc?.ambiguous_beats != null ||
    pac?.ambiguous_beats != null ||
    analysis?.beats?.ambiguous != null
  const ambiguousCount = Math.max(
    pvc?.ambiguous_beats ?? 0,
    pac?.ambiguous_beats ?? 0,
    ambiguousBeats.length,
  )

  // The section rows carry a generic `probability`; the shared timeline keeps
  // the model-specific probabilities. Prefer the timeline so a PAC event never
  // displays the PVC score (the backend helper falls back to PVC first).
  const timelineByBeat = new Map(
    (analysis?.beats?.timeline ?? []).map((beat) => [beat.beat_index, beat]),
  )
  const events: EventRow[] = [
    ...(pvc?.beats ?? []).map((event) => ({
      kind: 'PVC' as const,
      event,
      probability:
        timelineByBeat.get(event.beat_index)?.pvc_probability ?? event.probability ?? null,
    })),
    ...(pac?.beats ?? []).map((event) => ({
      kind: 'PAC' as const,
      event,
      probability:
        timelineByBeat.get(event.beat_index)?.pac_probability ?? event.probability ?? null,
    })),
  ].sort((a, b) => a.event.seconds - b.event.seconds)
  const visibleEvents = events.slice(0, EVENT_LIMIT)

  const analyzedBeats =
    pvc?.analyzed_beats ?? pac?.analyzed_beats ?? analysis?.beats?.analyzed_beats ?? null

  const present = [pvc, pac].filter((section): section is BeatSection => Boolean(section))
  const bothNegative =
    present.length > 0 &&
    present.every((section) => section.available === true && section.count === 0)

  return (
    <section className="analysis-box">
      <h3>{heading}</h3>
      <div className="analysis-box__body">
        <div className="beat-model">
          {only !== 'pac' && (
            <BeatModelSummary
              label="Premature ventricular contractions (PVC)"
              section={pvc}
            />
          )}
          {only !== 'pvc' && (
            <BeatModelSummary
              label="Premature atrial contractions (PAC)"
              section={pac}
            />
          )}
        </div>

        <div className="mini-metric" style={{ marginTop: '0.5rem' }}>
          Ambiguous beats
          <strong>
            {ambiguousAvailable ? String(ambiguousCount) : 'not available'}
          </strong>
        </div>

        {ambiguousBeats.length > 0 ? (
          <>
            <span className="analysis-section-label">
              Ambiguous beats (both models positive)
            </span>
            <ul className="beat-events">
              {ambiguousBeats.slice(0, AMBIGUOUS_LIMIT).map((beat) => (
                <li key={`ambiguous-${beat.beat_index}`}>
                  <span className="beat-event__kind beat-event__kind--ambiguous">
                    Beat {beat.beat_index}
                  </span>
                  <span>{formatBeatTimestamp(beat.seconds)}</span>
                  <span className="mono">
                    PVC {formatPercentage(
                      beat.pvc_probability == null ? null : beat.pvc_probability * 100,
                    )}{' '}
                    · PAC{' '}
                    {formatPercentage(
                      beat.pac_probability == null ? null : beat.pac_probability * 100,
                    )}
                  </span>
                </li>
              ))}
            </ul>
            {ambiguousBeats.length > AMBIGUOUS_LIMIT && (
              <p className="ai-ml__meta">
                +{ambiguousBeats.length - AMBIGUOUS_LIMIT} more ambiguous beats
              </p>
            )}
          </>
        ) : ambiguousCount > 0 ? (
          <p className="ai-ml__meta">
            {ambiguousCount} ambiguous beat{ambiguousCount === 1 ? '' : 's'} counted in the
            analysed beats but not in either section; timestamps were not stored.
          </p>
        ) : null}

        <span className="analysis-section-label">Beat events</span>
        {visibleEvents.length > 0 ? (
          <>
            <ul className="beat-events">
              {visibleEvents.map(({ kind, event, probability }) => (
                <li key={`${kind}-${event.beat_index}`}>
                  <span
                    className={`beat-event__kind beat-event__kind--${kind.toLowerCase()}`}
                  >
                    {kind}
                  </span>
                  <span>Beat {event.beat_index}</span>
                  <span>{formatBeatTimestamp(event.seconds, event.timestamp)}</span>
                  <span className="mono">
                    {formatPercentage(probability == null ? null : probability * 100)}
                  </span>
                </li>
              ))}
            </ul>
            {events.length > visibleEvents.length && (
              <p className="ai-ml__meta">
                Showing {visibleEvents.length} of {events.length} events ·{' '}
                {events.length - visibleEvents.length} more in technical details.
              </p>
            )}
          </>
        ) : (
          <p className="ai-ml__meta">
            {bothNegative
              ? `No ${
                  only ? only.toUpperCase() : 'PVC or PAC'
                } beat crossed its threshold, and no beat timestamps were stored.`
              : events.length === 0 && ((pvc?.count ?? 0) > 0 || (pac?.count ?? 0) > 0)
                ? 'Positive beats were counted but their timestamps were not stored.'
                : 'Beat event timestamps are not available for this analysis.'}
          </p>
        )}

        {analyzedBeats == null && (
          <p className="ai-ml__meta">
            The number of analysed beats was not stored, so the burden cannot be interpreted.
          </p>
        )}

        {pvc?.afib_context_note && <p className="ai-ml__meta">{pvc.afib_context_note}</p>}

        {pac && (
          <p className="rhythm-note">
            {pac.afib_context_note
              ? `${pac.afib_context_note} `
              : ''}
            The PAC model has low sensitivity; a negative result does not prove PACs are absent.
          </p>
        )}

        <p className="ai-card__disclaimer">
          Counts are screening detections, not confirmed diagnoses. A clinician must review the
          recording before any clinical decision.
        </p>
      </div>
    </section>
  )
}
