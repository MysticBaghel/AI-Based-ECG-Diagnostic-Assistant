import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { AdviceResult } from '@/shared/types'

import { AIResultsCard } from './AIResultsCard'
import { baseAnalysis, makeAnalysis } from './analysisFixture'

const unavailableAdvice: AdviceResult = {
  available: false,
  reason: 'No advisory provider produced a response.',
  provider: 'template',
  provider_model: null,
  prompt_version: 'ecg-advisor-v3',
  generated_at: null,
  case: 'unavailable',
  risk_level: 'unknown',
  headline: '',
  summary: '',
  recommendations: [],
  red_flags: [],
  confidence_note: '',
  disclaimer: 'Automated screening aid, not a medical diagnosis.',
  input: {},
}

describe('AIResultsCard', () => {
  it('explains a not-run analysis instead of inventing a result', () => {
    render(<AIResultsCard status="not_run" analysis={null} />)

    expect(screen.getByText('Analysis has not run yet.')).toBeInTheDocument()
  })

  it('handles the new partial status when no result is stored', () => {
    render(<AIResultsCard status="partial" analysis={null} />)

    expect(screen.getByText('Analysis partially completed.')).toBeInTheDocument()
  })

  it('states advice unavailability and renders findings/warnings/quality limitations only', () => {
    render(
      <AIResultsCard
        status="partial"
        analysis={makeAnalysis({
          status: 'partial',
          advice: unavailableAdvice,
          findings: ['A screening pattern was flagged.'],
          warnings: ['Preprocessing was inferred.'],
          quality_limitations: ['Only 20 s of signal were usable.'],
        })}
      />,
    )

    expect(screen.getByText(/AI advice unavailable/i)).toBeInTheDocument()
    expect(screen.getByText(/No advisory provider produced a response/i)).toBeInTheDocument()
    expect(screen.getByText('A screening pattern was flagged.')).toBeInTheDocument()
    expect(screen.getByText('Preprocessing was inferred.')).toBeInTheDocument()
    expect(screen.getByText('Only 20 s of signal were usable.')).toBeInTheDocument()
    // The classifier detail moved to the model cards, so this card must not
    // manufacture a probability.
    expect(screen.queryByText(/Probability/i)).not.toBeInTheDocument()
    expect(screen.queryByText('82%')).not.toBeInTheDocument()
  })

  it('renders the advisory and the flat findings lists when available', () => {
    render(
      <AIResultsCard
        status="completed"
        analysis={makeAnalysis({
          advice: baseAnalysis.advice,
          findings: ['Measured heart rate: 91 bpm from 89 validated beats.'],
        })}
      />,
    )

    expect(screen.getByText('Irregular rhythm pattern flagged')).toBeInTheDocument()
    expect(
      screen.getByText(/The rhythm model suggests atrial fibrillation/i),
    ).toBeInTheDocument()
    expect(
      screen.getByText(/Arrange prompt clinical review and a 12-lead ECG/i),
    ).toBeInTheDocument()
    expect(screen.getByText(/Chest pain, pressure or tightness/i)).toBeInTheDocument()
    expect(
      screen.getByText('Measured heart rate: 91 bpm from 89 validated beats.'),
    ).toBeInTheDocument()
  })

  it('still renders a pre-integration analysis through the legacy ai block', () => {
    render(
      <AIResultsCard
        status="completed"
        analysis={makeAnalysis({
          abnormality: undefined,
          rhythm: undefined,
          pvc: undefined,
          pac: undefined,
          beats: undefined,
          models: undefined,
          findings: ['Legacy classifier finding.'],
          advice: unavailableAdvice,
          ai: {
            available: true,
            reason: '',
            model_name: 'legacy-cnn',
            model_version: '1',
            classes: ['Normal', 'AFib'],
            predicted_class: 'Normal',
            probabilities: { Normal: 0.82, AFib: 0.18 },
            analyzed_at: '2026-10-28T10:00:00Z',
          },
        })}
      />,
    )

    expect(screen.getByText('Legacy classifier finding.')).toBeInTheDocument()
    expect(screen.getByText(/stored before the five-model pipeline/i)).toBeInTheDocument()
    expect(screen.getByText(/AI advice unavailable/i)).toBeInTheDocument()
  })
})
