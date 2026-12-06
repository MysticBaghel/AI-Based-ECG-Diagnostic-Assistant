import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { ScreeningFindings } from './ScreeningFindings'
import {
  abnormalityFixture,
  makeAnalysis,
  pacFixture,
  rhythmFixture,
} from './analysisFixture'

describe('ScreeningFindings', () => {
  it('uses detected / not detected / insufficient states per row', () => {
    render(
      <ScreeningFindings
        analysis={makeAnalysis({
          rhythm: rhythmFixture,
          pac: {
            ...pacFixture,
            status: 'insufficient_data',
            available: true,
            count: null,
            analyzed_beats: 0,
            reason: 'No eligible beat had both neighbouring R-peaks.',
          },
          abnormality: { ...abnormalityFixture, status: 'limited', available: true },
        })}
      />,
    )

    expect(screen.getByText('Atrial fibrillation')).toBeInTheDocument()
    expect(screen.getByText('Detected')).toBeInTheDocument()
    expect(screen.getAllByText('Not detected').length).toBeGreaterThan(0)
    expect(screen.getByText('Insufficient usable signal')).toBeInTheDocument()
    expect(screen.getAllByText('Inconclusive').length).toBeGreaterThan(0)
    expect(screen.getByText(/not a negative finding/i)).toBeInTheDocument()
  })

  it('keeps detail, scores and beat events inside the expanded row', () => {
    const { container } = render(
      <ScreeningFindings analysis={makeAnalysis()} />,
    )

    const rows = container.querySelectorAll('details.finding-row')
    expect(rows).toHaveLength(4)
    expect(screen.getByText('Rhythm (AFib)')).toBeInTheDocument()
    expect(screen.getByText('PVC beat findings')).toBeInTheDocument()
    expect(screen.getByText('PAC beat findings')).toBeInTheDocument()
  })
})
