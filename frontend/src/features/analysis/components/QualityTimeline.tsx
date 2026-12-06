import type { TimeRegion } from '@/shared/types'

import { formatDecimal } from './analysisDisplay'

function clampRegion(region: TimeRegion, total: number): [number, number] | null {
  const start = Math.max(0, Math.min(total, region.start_seconds))
  const end = Math.max(0, Math.min(total, region.end_seconds))
  return end > start ? [start, end] : null
}

/**
 * A horizontal, at-a-glance map of accepted and excluded recording time.
 *
 * The bar is drawn from the stored regions, not from per-window scores, so it
 * stays accurate when the quality gate is bypassed for diagnostics. Durations
 * are shown separately because a bar alone cannot tell the reader how many
 * seconds were usable.
 */
export function QualityTimeline({
  totalSeconds,
  usableRegions,
  excludedRegions,
  usableSeconds,
  diagnostic = false,
}: {
  totalSeconds: number
  usableRegions: TimeRegion[]
  excludedRegions: TimeRegion[]
  usableSeconds?: number | null
  /** Quality classifications were reported but not applied as exclusions. */
  diagnostic?: boolean
}) {
  if (!Number.isFinite(totalSeconds) || totalSeconds <= 0) {
    return (
      <p className="muted small">
        Recording duration is unavailable, so accepted and excluded intervals cannot be placed on a
        timeline.
      </p>
    )
  }

  const usable = usableRegions
    .map((region) => clampRegion(region, totalSeconds))
    .filter((region): region is [number, number] => region !== null)
  const excluded = excludedRegions
    .map((region) => clampRegion(region, totalSeconds))
    .filter((region): region is [number, number] => region !== null)

  const usableDuration =
    usableSeconds ?? usable.reduce((sum, [start, end]) => sum + (end - start), 0)
  const excludedDuration = diagnostic
    ? excluded.reduce((sum, [start, end]) => sum + (end - start), 0)
    : Math.max(0, totalSeconds - usableDuration)

  return (
    <div className="quality-timeline">
      <div className="quality-timeline__summary">
        <div>
          <span>Total recording</span>
          <strong>{formatDecimal(totalSeconds, 1, ' s')}</strong>
        </div>
        <div>
          <span>Usable signal</span>
          <strong className="quality-timeline__usable">
            {formatDecimal(usableDuration, 1, ' s')}
          </strong>
        </div>
        <div>
          <span>{diagnostic ? 'Quality-classified noisy (not excluded)' : 'Excluded'}</span>
          <strong className={excludedDuration > 0 ? 'quality-timeline__excluded' : ''}>
            {formatDecimal(excludedDuration, 1, ' s')}
          </strong>
        </div>
      </div>

      <div
        className="quality-timeline__track"
        role="img"
        aria-label={`Recording quality timeline: ${formatDecimal(
          usableDuration,
          1,
        )} seconds usable and ${formatDecimal(excludedDuration, 1)} seconds excluded out of ${formatDecimal(
          totalSeconds,
          1,
        )} seconds.`}
      >
        {usable.map(([start, end]) => (
          <span
            key={`usable-${start}-${end}`}
            className="quality-timeline__segment quality-timeline__segment--usable"
            style={{
              left: `${(start / totalSeconds) * 100}%`,
              width: `${((end - start) / totalSeconds) * 100}%`,
            }}
            title={`Usable ${start.toFixed(1)}–${end.toFixed(1)} s`}
          />
        ))}
        {excluded.map(([start, end]) => (
          <span
            key={`excluded-${start}-${end}`}
            className="quality-timeline__segment quality-timeline__segment--excluded"
            style={{
              left: `${(start / totalSeconds) * 100}%`,
              width: `${((end - start) / totalSeconds) * 100}%`,
            }}
            title={`Excluded ${start.toFixed(1)}–${end.toFixed(1)} s`}
          />
        ))}
      </div>

      <div className="quality-timeline__axis">
        <span>0 s</span>
        <span>{(totalSeconds / 2).toFixed(0)} s</span>
        <span>{totalSeconds.toFixed(0)} s</span>
      </div>

      <div className="quality-timeline__legend">
        <span>
          <span className="quality-timeline__swatch quality-timeline__swatch--usable" />
          Accepted signal
        </span>
        <span>
          <span className="quality-timeline__swatch quality-timeline__swatch--excluded" />
          Excluded signal
        </span>
      </div>
    </div>
  )
}
