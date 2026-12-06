import type { TimeRegion } from '@/shared/types'

/** `null`/`undefined`/NaN render as an em dash — never as a fabricated zero. */
export function formatDecimal(
  value: number | null | undefined,
  digits = 1,
  suffix = '',
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return `${value.toFixed(digits)}${suffix}`
}

/** A probability in `[0, 1]` as a percentage, e.g. `0.9963` -> `99.6%`. */
export function formatProbability(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return `${(value * 100).toFixed(digits)}%`
}

/** A percentage already expressed as `0..100`, e.g. `100` -> `100.0%`. */
export function formatPercentage(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return `${value.toFixed(digits)}%`
}

/** Counts from the beat models. `null` means "did not run", never zero. */
export function formatCount(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return 'not available'
  }
  return String(value)
}

/** "0.0–60.0 s" for a region, capped for compact display. */
export function formatRegion(region: TimeRegion): string {
  return `${region.start_seconds.toFixed(1)}–${region.end_seconds.toFixed(1)} s`
}

/**
 * Beat timestamps: seconds into the recording plus the wall-clock time when the
 * pipeline supplied one. The seconds value is the alignment source of truth.
 */
export function formatBeatTimestamp(seconds: number, timestamp?: string | null): string {
  const at = `${seconds.toFixed(2)} s`
  if (!timestamp) return at
  const date = new Date(timestamp)
  if (Number.isNaN(date.getTime())) return at
  const clock = new Intl.DateTimeFormat(undefined, {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).format(date)
  return `${at} · ${clock}`
}
