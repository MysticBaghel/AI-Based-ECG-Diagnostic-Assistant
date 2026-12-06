import { render, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type uPlot from 'uplot'

const { plots } = vi.hoisted(() => ({
  plots: [] as { data: unknown }[],
}))

vi.mock('uplot', () => {
  class FakeUPlot {
    data: unknown

    constructor(_options: unknown, data: unknown, host: HTMLElement) {
      this.data = data
      plots.push(this)
      void host
    }

    setData(data: unknown) {
      this.data = data
    }

    redraw() {}

    destroy() {}
  }

  return { default: FakeUPlot }
})

import { EcgChart } from './EcgChart'
import { drawEcgOverlays } from './ecgOverlays'

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}

function fakeContext() {
  return {
    save: vi.fn(),
    restore: vi.fn(),
    beginPath: vi.fn(),
    rect: vi.fn(),
    clip: vi.fn(),
    fillRect: vi.fn(),
    stroke: vi.fn(),
    moveTo: vi.fn(),
    lineTo: vi.fn(),
    closePath: vi.fn(),
    fill: vi.fn(),
    setLineDash: vi.fn(),
    fillStyle: '',
    strokeStyle: '',
    lineWidth: 0,
  }
}

describe('EcgChart', () => {
  beforeEach(() => {
    plots.length = 0
    vi.stubGlobal('ResizeObserver', ResizeObserverStub)
    // jsdom reports a zero-width layout; the chart waits for a real width.
    Object.defineProperty(HTMLElement.prototype, 'clientWidth', {
      configurable: true,
      get: () => 640,
    })
  })

  it('applies samples that were already present when the plot was created', async () => {
    // The analysis page renders a spinner until the window's chunks arrive, so
    // this component mounts with `x`/`y` populated - the case that used to
    // produce a blank grid.
    render(<EcgChart x={[0, 0.5, 1]} y={[0.1, 0.2, 0.1]} height={250} theme="paper" />)

    await waitFor(() => expect(plots.length).toBeGreaterThan(0))
    const plot = plots[plots.length - 1]
    expect(plot.data).toEqual([
      [0, 0.5, 1],
      [0.1, 0.2, 0.1],
    ])
  })

  it('draws beat markers and shaded regions through the draw hook', () => {
    const ctx = fakeContext()
    const u = {
      ctx,
      bbox: { left: 0, top: 0, width: 100, height: 50 },
      valToPos: (value: number) => value * 10,
    } as unknown as uPlot

    drawEcgOverlays(
      u,
      [
        { seconds: 2, kind: 'pvc' },
        { seconds: 5, kind: 'rpeak' },
      ],
      [
        { startSeconds: 0, endSeconds: 5, kind: 'afib' },
        { startSeconds: 6, endSeconds: 8, kind: 'excluded' },
      ],
      true,
    )

    // One fill per region, then marker lines/triangles and a clamped canvas.
    expect(ctx.fillRect).toHaveBeenCalledTimes(2)
    expect(ctx.fill).toHaveBeenCalled()
    expect(ctx.stroke).toHaveBeenCalled()
    expect(ctx.setLineDash).toHaveBeenCalledWith([])
    expect(ctx.restore).toHaveBeenCalled()
  })

  it('does not touch the canvas when there are no annotations', () => {
    const ctx = fakeContext()
    const u = {
      ctx,
      bbox: { left: 0, top: 0, width: 100, height: 50 },
      valToPos: (value: number) => value * 10,
    } as unknown as uPlot

    drawEcgOverlays(u, [], [], true)

    expect(ctx.save).not.toHaveBeenCalled()
    expect(ctx.fillRect).not.toHaveBeenCalled()
  })
})
