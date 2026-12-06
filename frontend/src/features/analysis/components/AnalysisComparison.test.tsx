import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { AnalysisComparison } from './AnalysisComparison'
import { comparisonFixture } from './analysisFixture'

describe('AnalysisComparison', () => {
  it('shows the two modes side by side without merging them', () => {
    render(
      <AnalysisComparison comparison={comparisonFixture} />,
    )

    expect(screen.getByText('Gated vs ungated comparison')).toBeInTheDocument()
    expect(screen.getAllByText('Gated (clinical)').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Ungated (research)').length).toBeGreaterThan(0)
    expect(screen.getByText('Not detected (limited coverage)')).toBeInTheDocument()
    expect(screen.getByText('Detected')).toBeInTheDocument()
    expect(screen.getByText('50.0 s · 41.7%')).toBeInTheDocument()
    expect(screen.getByText('120.0 s · 100.0%')).toBeInTheDocument()
    expect(screen.getAllByText('7 / 12').length).toBe(1)
  })

  it('renders recording-specific matrices for both modes inside the details', () => {
    render(
      <AnalysisComparison comparison={comparisonFixture} />,
    )

    expect(
      screen.getByText('Recording-specific evaluation, both modes'),
    ).toBeInTheDocument()
    expect(screen.getAllByText('AFib · recording').length).toBe(2)
  })

  it('does not render when no comparison run exists', () => {
    const { container } = render(
      <AnalysisComparison
        comparison={{
          available: false,
          current_mode: 'clinical',
          reason: 'Run the other mode.',
        }}
      />,
    )

    expect(container).toBeEmptyDOMElement()
  })
})


describe('AnalysisComparison without quality assessment', () => {
  it('does not show cached quality rows when quality was not assessed', () => {
    render(
      <AnalysisComparison comparison={comparisonFixture} showQuality={false} />,
    )

    expect(screen.queryByText('Quality-classified clean')).not.toBeInTheDocument()
    expect(screen.queryByText('Quality windows noisy')).not.toBeInTheDocument()
    expect(screen.queryByText('Diagnostic noisy time')).not.toBeInTheDocument()
    expect(screen.getByText('AFib')).toBeInTheDocument()
  })
})
