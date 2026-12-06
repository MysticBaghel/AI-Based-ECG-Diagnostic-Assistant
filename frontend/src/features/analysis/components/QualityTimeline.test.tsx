import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { QualityTimeline } from './QualityTimeline'

describe('QualityTimeline', () => {
  it('shows total, usable and excluded durations with the matching segments', () => {
    const { container } = render(
      <QualityTimeline
        totalSeconds={60}
        usableSeconds={40}
        usableRegions={[
          { start_seconds: 0, end_seconds: 20 },
          { start_seconds: 40, end_seconds: 60 },
        ]}
        excludedRegions={[{ start_seconds: 20, end_seconds: 40 }]}
      />,
    )

    expect(screen.getByText('60.0 s')).toBeInTheDocument()
    expect(screen.getByText('40.0 s')).toBeInTheDocument()
    expect(screen.getByText('20.0 s')).toBeInTheDocument()
    expect(container.querySelectorAll('.quality-timeline__segment--usable')).toHaveLength(2)
    expect(container.querySelectorAll('.quality-timeline__segment--excluded')).toHaveLength(1)
    expect(screen.getByRole('img', { name: /60.0 seconds/ })).toBeInTheDocument()
  })

  it('does not render a timeline without a recording duration', () => {
    render(
      <QualityTimeline
        totalSeconds={0}
        usableRegions={[]}
        excludedRegions={[]}
        usableSeconds={0}
      />,
    )

    expect(screen.getByText(/duration is unavailable/i)).toBeInTheDocument()
  })
})
