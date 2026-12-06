import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { AnalysisSummaryCard } from './AnalysisSummaryCard'
import {
  baseAnalysis,
  makeAnalysis,
  qualityFixture,
  rhythmFixture,
} from './analysisFixture'

const baseProps = { active: false, busy: false, onRun: () => {} }

describe('AnalysisSummaryCard', () => {
  it('reports a partial five-model run as a limited assessment', () => {
    render(
      <AnalysisSummaryCard
        {...baseProps}
        analysis={makeAnalysis({
          status: 'partial',
          rhythm: { ...rhythmFixture, status: 'non_af', afib_detected: false },
        })}
        status="partial"
      />,
    )

    expect(screen.getByText('Limited assessment')).toBeInTheDocument()
    expect(
      screen.getByText(/negative finding cannot be assumed/i),
    ).toBeInTheDocument()
  })

  it('never calls an unusable signal normal', () => {
    render(
      <AnalysisSummaryCard
        {...baseProps}
        analysis={makeAnalysis({
          status: 'unusable',
          signal: {
            ...baseAnalysis.signal,
            quality: {
              ...qualityFixture,
              status: 'unusable',
              usable: false,
              usable_seconds: 0,
              usable_percentage: 0,
              reasons: ['The deterministic signal checks failed.'],
            },
          },
        })}
        status="unusable"
      />,
    )

    expect(screen.getByText('Insufficient usable signal')).toBeInTheDocument()
    expect(screen.getByText(/deterministic signal checks failed/i)).toBeInTheDocument()

    const card = screen.getByText('Insufficient usable signal').closest('section')
    expect(card).not.toBeNull()
    expect(card).not.toHaveTextContent(/\bnormal\b/i)
  })

  it('prioritises the AFib finding when the rhythm model flagged it', () => {
    render(
      <AnalysisSummaryCard
        {...baseProps}
        analysis={makeAnalysis()}
        status="completed"
      />,
    )

    expect(screen.getByText('Abnormality patterns detected')).toBeInTheDocument()
    expect(
      screen.getByText(/clinical review is recommended; this is not a diagnosis/i),
    ).toBeInTheDocument()
  })
})
