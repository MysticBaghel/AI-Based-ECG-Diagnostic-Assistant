import type uPlot from 'uplot'

export type EcgMarkerKind = 'rpeak' | 'pvc' | 'pac' | 'ambiguous'

/** A point event drawn on the time axis, in the chart's seconds. */
export interface EcgChartMarker {
  seconds: number
  kind: EcgMarkerKind
  label?: string
}

export type EcgRegionKind = 'afib' | 'excluded'

/** A shaded time span, in the chart's seconds. */
export interface EcgChartRegion {
  startSeconds: number
  endSeconds: number
  kind: EcgRegionKind
  label?: string
}

function markerColor(kind: EcgMarkerKind, paper: boolean): string {
  switch (kind) {
    case 'pvc':
      return '#d97706'
    case 'pac':
      return '#7c3aed'
    case 'ambiguous':
      return '#dc2626'
    default:
      return paper ? 'rgba(13, 47, 63, 0.45)' : 'rgba(45, 212, 191, 0.6)'
  }
}

/**
 * Draw the optional overlays on uPlot's canvas. Kept outside React so the plot
 * can redraw annotations without rebuilding the chart or its data.
 */
export function drawEcgOverlays(
  u: uPlot,
  markers: EcgChartMarker[],
  regions: EcgChartRegion[],
  paper: boolean,
) {
  if (markers.length === 0 && regions.length === 0) return
  const { ctx, bbox } = u
  if (!ctx || !bbox || bbox.width <= 0 || bbox.height <= 0) return

  const left = bbox.left
  const top = bbox.top
  const right = bbox.left + bbox.width
  const bottom = bbox.top + bbox.height

  ctx.save()
  ctx.beginPath()
  ctx.rect(left, top, bbox.width, bbox.height)
  ctx.clip()

  for (const region of regions) {
    const rawStart = u.valToPos(region.startSeconds, 'x')
    const rawEnd = u.valToPos(region.endSeconds, 'x')
    if (!Number.isFinite(rawStart) || !Number.isFinite(rawEnd)) continue
    const from = Math.max(left, Math.min(rawStart, rawEnd))
    const to = Math.min(right, Math.max(rawStart, rawEnd))
    if (to <= from) continue

    if (region.kind === 'excluded') {
      ctx.fillStyle = paper ? 'rgba(100, 116, 139, 0.18)' : 'rgba(148, 163, 184, 0.2)'
    } else {
      ctx.fillStyle = paper ? 'rgba(220, 38, 38, 0.1)' : 'rgba(248, 113, 113, 0.16)'
    }
    ctx.fillRect(from, top, to - from, bbox.height)

    if (region.kind === 'afib') {
      ctx.strokeStyle = paper ? 'rgba(220, 38, 38, 0.35)' : 'rgba(248, 113, 113, 0.5)'
      ctx.lineWidth = 1
      ctx.beginPath()
      ctx.moveTo(from, top)
      ctx.lineTo(from, bottom)
      ctx.moveTo(to, top)
      ctx.lineTo(to, bottom)
      ctx.stroke()
    }
  }

  for (const marker of markers) {
    const x = u.valToPos(marker.seconds, 'x')
    if (!Number.isFinite(x) || x < left || x > right) continue
    const color = markerColor(marker.kind, paper)

    if (marker.kind === 'rpeak') {
      ctx.strokeStyle = color
      ctx.lineWidth = 1
      ctx.beginPath()
      ctx.moveTo(x, bottom - 5)
      ctx.lineTo(x, bottom)
      ctx.stroke()
      continue
    }

    ctx.strokeStyle = color
    ctx.lineWidth = 1.25
    if (marker.kind === 'ambiguous') ctx.setLineDash([3, 2])
    ctx.beginPath()
    ctx.moveTo(x, top)
    ctx.lineTo(x, bottom)
    ctx.stroke()
    ctx.setLineDash([])

    ctx.fillStyle = color
    ctx.beginPath()
    ctx.moveTo(x - 3.5, top)
    ctx.lineTo(x + 3.5, top)
    ctx.lineTo(x, top + 6)
    ctx.closePath()
    ctx.fill()
  }

  ctx.restore()
}
