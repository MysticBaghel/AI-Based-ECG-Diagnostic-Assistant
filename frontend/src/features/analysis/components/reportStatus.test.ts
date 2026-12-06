import { describe, expect, it } from 'vitest'

import { findingState, overallAssessment, rhythmFindingState } from './reportStatus'
import { baseAnalysis, makeAnalysis, rhythmFixture } from './analysisFixture'

const negativeRhythm = { ...rhythmFixture, status: 'non_af', afib_detected: false, regions: [] }

describe('overallAssessment', () => {
  it('reports a fully completed negative run as no significant patterns', () => {
    const result = overallAssessment(
      makeAnalysis({ rhythm: negativeRhythm, status: 'completed' }),
      'completed',
    )
    expect(result.label).toBe('No significant patterns detected')
    expect(result.detail).toMatch(/not proof of health/i)
  })

  it('reports an unusable recording as insufficient signal, not negative', () => {
    const result = overallAssessment(
      makeAnalysis({
        status: 'unusable',
        rhythm: negativeRhythm,
        signal: {
          ...baseAnalysis.signal,
          quality: {
            ...baseAnalysis.signal.quality,
            usable: false,
            status: 'unusable',
            reasons: ['The signal is flat.'],
          },
        },
      }),
      'unusable',
    )
    expect(result.label).toBe('Insufficient usable signal')
    expect(result.tone).toBe('bad')
  })

  it('reports a partial run as a limited assessment', () => {
    const result = overallAssessment(
      makeAnalysis({ status: 'partial', rhythm: negativeRhythm }),
      'partial',
    )
    expect(result.label).toBe('Limited assessment')
  })

  it('turns a low-coverage negative AFib result into a limited assessment', () => {
    const result = overallAssessment(
      makeAnalysis({
        rhythm: {
          ...negativeRhythm,
          coverage_limited: true,
          coverage_percentage: 41.7,
          coverage_reason:
            'The rhythm model analysed 41.7% of the recording after quality gating.',
        },
      }),
      'completed',
    )

    expect(result.label).toBe('Limited assessment')
    expect(result.detail).toMatch(/41.7% of the recording/i)
  })

  it('marks an experimental run without quality assessment as limited', () => {
    const result = overallAssessment(
      makeAnalysis({
        quality_assessed: false,
        rhythm: { ...negativeRhythm, status: 'non_af', afib_detected: false },
      }),
      'completed',
    )
    expect(result.label).toBe('Limited assessment')
    expect(result.detail).toMatch(/signal quality was not assessed/i)
  })

  it('reports an analysis that has not run as unavailable', () => {
    const result = overallAssessment(null, 'not_run')
    expect(result.label).toBe('Analysis unavailable')
  })
})

describe('findingState', () => {
  it('never renders a missing or unavailable model as not detected', () => {
    expect(findingState(null, 'beat').label).toBe('Model unavailable')
    expect(findingState({ status: 'unavailable', available: false }, 'morphology').label).toBe(
      'Model unavailable',
    )
    expect(findingState({ status: 'limited', available: true }, 'morphology').label).toBe(
      'Inconclusive',
    )
    expect(
      findingState({ status: 'insufficient_data', available: true }, 'rhythm').label,
    ).toBe('Insufficient usable signal')
  })

  it('does not show a green AFib negative when coverage was limited', () => {
    const analysis = makeAnalysis({
      rhythm: { ...negativeRhythm, coverage_limited: true },
    })
    expect(rhythmFindingState(analysis).label).toBe('Inconclusive')
  })

  it('distinguishes a negative run from a run that analysed zero beats', () => {
    expect(
      findingState({ status: 'negative', available: true, analyzed_beats: 10 }, 'beat').label,
    ).toBe('Not detected')
    expect(
      findingState({ status: 'negative', available: true, analyzed_beats: 0 }, 'beat').label,
    ).toBe('Insufficient usable signal')
  })
})
