import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { AbnormalityCard } from './AbnormalityCard'
import { abnormalityFixture, makeAnalysis } from './analysisFixture'

describe('AbnormalityCard', () => {
  it('renders per-class probabilities, thresholds and NORM separately', () => {
    render(<AbnormalityCard analysis={makeAnalysis()} />)

    expect(screen.getByText('No pattern above threshold')).toBeInTheDocument()
    // NORM is shown in its own section, not as an abnormality category.
    expect(
      screen.getByText('Normal morphology pattern (above threshold)'),
    ).toBeInTheDocument()
    expect(screen.getByText('Abnormality categories')).toBeInTheDocument()

    // CD 0.726 and HYP 0.6921 are reported to one decimal place.
    expect(screen.getByText('72.6%')).toBeInTheDocument()
    expect(screen.getByText('69.2%')).toBeInTheDocument()
    // CD's threshold marker is labelled with its own threshold.
    expect(screen.getByText(/threshold 79.4% · 2\/6 windows/)).toBeInTheDocument()
    expect(screen.getByText(/trained on PTB-XL lead III/i)).toBeInTheDocument()
    expect(screen.getByText(/patterns, not confirmed diagnoses/i)).toBeInTheDocument()
  })

  it('flags a per-class pattern and lists the positive category', () => {
    render(
      <AbnormalityCard
        analysis={makeAnalysis({
          abnormality: {
            ...abnormalityFixture,
            status: 'positive',
            positive_categories: ['CD'],
            classes: {
              ...abnormalityFixture.classes,
              CD: {
                ...abnormalityFixture.classes!.CD,
                probability: 0.85,
                positive: true,
              },
            },
          },
        })}
      />,
    )

    expect(screen.getByText('Pattern flagged')).toBeInTheDocument()
    expect(screen.getByText(/Above-threshold pattern: CD/i)).toBeInTheDocument()
    expect(screen.getByText('85.0%')).toBeInTheDocument()
    expect(screen.getAllByText('Above threshold').length).toBeGreaterThan(1)
  })

  it('renders an unavailable section with its reason instead of a negative result', () => {
    render(
      <AbnormalityCard
        analysis={makeAnalysis({
          abnormality: {
            ...abnormalityFixture,
            status: 'unavailable',
            available: false,
            reason: 'PTB-XL model file not found.',
            classes: {},
            positive_categories: [],
          },
        })}
      />,
    )

    expect(screen.getByText(/Morphology model unavailable/i)).toBeInTheDocument()
    expect(screen.getByText(/PTB-XL model file not found/i)).toBeInTheDocument()
    expect(screen.getByText(/This is not a negative finding/i)).toBeInTheDocument()
    expect(screen.queryByText('No pattern above threshold')).not.toBeInTheDocument()
  })

  it('renders missing section data as unavailable', () => {
    render(<AbnormalityCard analysis={makeAnalysis({ abnormality: undefined })} />)

    expect(screen.getByText(/Abnormality patterns unavailable/i)).toBeInTheDocument()
  })
})
