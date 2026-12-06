import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { BeatEvent } from '@/shared/types'

import { BeatFindingsCard } from './BeatFindingsCard'
import { baseAnalysis, makeAnalysis, pacFixture, pvcFixture } from './analysisFixture'

function beatEvents(count: number): BeatEvent[] {
  return Array.from({ length: count }, (_, index) => ({
    beat_index: index + 1,
    sample: 250 * (index + 1),
    seconds: 1.5 * (index + 1),
    timestamp: `2026-12-06T10:00:${String(index + 1).padStart(2, '0')}.000000+00:00`,
    probability: 0.91,
    classification: 'pvc',
    quality: 'clean',
  }))
}

describe('BeatFindingsCard', () => {
  it('renders real zero counts as zero and keeps the PAC low-sensitivity note', () => {
    render(<BeatFindingsCard analysis={makeAnalysis()} />)

    expect(screen.getAllByText('None detected')).toHaveLength(2)
    expect(screen.getAllByText('0').length).toBeGreaterThanOrEqual(2)
    expect(screen.getByText(/The PAC model has low sensitivity/i)).toBeInTheDocument()
  })

  it('renders null counts as "not available", never as zero', () => {
    render(
      <BeatFindingsCard
        analysis={makeAnalysis({
          pvc: {
            ...pvcFixture,
            status: 'unavailable',
            available: false,
            reason: 'PVC model file not found.',
            count: null,
            burden_percent: null,
            analyzed_beats: null,
          },
        })}
      />,
    )

    expect(screen.getAllByText('not available').length).toBeGreaterThanOrEqual(3)
    expect(screen.getAllByText('None detected')).toHaveLength(1)
    expect(screen.getByText(/PVC model file not found/i)).toBeInTheDocument()
  })

  it('shows ambiguous beats separately with both probabilities', () => {
    render(
      <BeatFindingsCard
        analysis={makeAnalysis({
          pvc: { ...pvcFixture, ambiguous_beats: 1 },
          pac: { ...pacFixture, ambiguous_beats: 1 },
          beats: {
            ...baseAnalysis.beats!,
            ambiguous: [
              {
                beat_index: 40,
                seconds: 12.48,
                pvc_probability: 0.72,
                pac_probability: 0.66,
              },
            ],
          },
        })}
      />,
    )

    expect(
      screen.getByText('Ambiguous beats (both models positive)'),
    ).toBeInTheDocument()
    expect(screen.getByText('Beat 40')).toBeInTheDocument()
    expect(screen.getByText(/PVC 72\.0%/)).toBeInTheDocument()
    expect(screen.getByText(/PAC 66\.0%/)).toBeInTheDocument()
  })

  it('caps the visible event list and reports how many are hidden', () => {
    render(
      <BeatFindingsCard
        analysis={makeAnalysis({
          pvc: {
            ...pvcFixture,
            status: 'positive',
            count: 15,
            burden_percent: 16.9,
            analyzed_beats: 89,
            beats: beatEvents(15),
          },
        })}
      />,
    )

    expect(screen.getByText('Detected')).toBeInTheDocument()
    expect(screen.getByText('16.9%')).toBeInTheDocument()
    expect(screen.getAllByText(/^Beat \d+$/)).toHaveLength(12)
    expect(screen.getByText(/Showing 12 of 15 events/i)).toBeInTheDocument()
    expect(screen.getByText(/3 more in technical details/i)).toBeInTheDocument()
  })

  it('uses the timeline PAC probability, not the generic section probability', () => {
    render(
      <BeatFindingsCard
        analysis={makeAnalysis({
          pac: {
            ...pacFixture,
            status: 'positive',
            count: 1,
            burden_percent: 1.1,
            beats: [
              {
                beat_index: 7,
                sample: 1750,
                seconds: 7,
                probability: 0.03,
                classification: 'pac',
              },
            ],
          },
          beats: {
            ...baseAnalysis.beats!,
            timeline: [
              ...(baseAnalysis.beats?.timeline ?? []),
              {
                beat_index: 7,
                sample: 1750,
                seconds: 7,
                analyzed: true,
                reason: '',
                pvc_probability: 0.03,
                pac_probability: 0.88,
                classification: 'pac',
              },
            ],
          },
        })}
      />,
    )

    expect(screen.getByText('88.0%')).toBeInTheDocument()
    expect(screen.queryByText('3.0%')).not.toBeInTheDocument()
  })

  it('renders missing beat sections as unavailable', () => {
    render(
      <BeatFindingsCard
        analysis={makeAnalysis({ pvc: undefined, pac: undefined })}
      />,
    )

    expect(screen.getByText(/Beat-level findings unavailable/i)).toBeInTheDocument()
  })
})
