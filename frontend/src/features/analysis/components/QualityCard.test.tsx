import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { QualityCard } from './QualityCard'
import { baseAnalysis, makeAnalysis, qualityFixture } from './analysisFixture'

describe('QualityCard', () => {
  it('shows usable seconds, percentage and the quality model', () => {
    render(<QualityCard analysis={makeAnalysis()} />)

    expect(screen.getByText('Good')).toBeInTheDocument()
    expect(screen.getByText('60.0 s · 100.0%')).toBeInTheDocument()
    expect(screen.getByText('ECG_Signal_Quality_CNN')).toBeInTheDocument()
    expect(screen.getByText(/All quality windows are clean/i)).toBeInTheDocument()
  })

  it('never implies a normal result when the signal is unusable', () => {
    render(
      <QualityCard
        analysis={makeAnalysis({
          signal: {
            ...baseAnalysis.signal,
            quality: {
              ...qualityFixture,
              status: 'unusable',
              usable: false,
              usable_seconds: 4,
              unusable_seconds: 56,
              usable_percentage: 6.7,
              reasons: ['Signal failed the quality gate.'],
              excluded_regions: [
                {
                  start_seconds: 10,
                  end_seconds: 60,
                  reason: 'noise_score 0.81 >= 0.5265',
                },
              ],
            },
          },
        })}
      />,
    )

    expect(screen.getByText('Unusable')).toBeInTheDocument()
    expect(screen.getByText(/not usable for automatic interpretation/i)).toBeInTheDocument()
    expect(screen.getByText('10.0–60.0 s')).toBeInTheDocument()
    expect(screen.getByText('noise_score 0.81 >= 0.5265')).toBeInTheDocument()

    const card = screen.getByRole('heading', { name: 'Signal Quality' }).closest('section')
    expect(card).not.toBeNull()
    expect(card).not.toHaveTextContent(/\bnormal\b/i)
  })

  it('renders missing quality data as unavailable, not as a clean result', () => {
    render(<QualityCard analysis={null} />)

    expect(screen.getByText(/Signal quality unavailable/i)).toBeInTheDocument()
    expect(screen.queryByText(/normal/i)).not.toBeInTheDocument()
  })
})

describe('QualityCard with assessment disabled', () => {
  it('shows Not assessed, coverage separately, and no quality timeline', () => {
    const { container } = render(
      <QualityCard
        analysis={makeAnalysis({
          quality_assessed: false,
          signal: {
            ...baseAnalysis.signal,
            quality: {
              ...qualityFixture,
              assessed: false,
              status: 'not_assessed',
              level: 'not_assessed',
              score: null,
              usable_seconds: 60,
              usable_percentage: 100,
              windows: [],
              usable_regions: [{ start_seconds: 0, end_seconds: 60 }],
              excluded_regions: [],
              diagnostic_excluded_regions: [],
            },
          },
        })}
      />,
    )

    expect(screen.getByText('Not assessed')).toBeInTheDocument()
    expect(screen.getByText('Analysis coverage')).toBeInTheDocument()
    expect(screen.getByText(/60.0 s of 60.0 s/)).toBeInTheDocument()
    expect(screen.queryByRole('img', { name: /quality timeline/i })).not.toBeInTheDocument()
    expect(container.querySelector('.quality-exclusions')).toBeNull()
    expect(screen.queryByText(/Poor/i)).not.toBeInTheDocument()
  })
})
