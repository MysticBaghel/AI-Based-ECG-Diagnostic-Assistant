import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { ConfusionMatrix } from './ConfusionMatrix'

const matrix: [[number, number], [number, number]] = [
  [3474, 105],
  [557, 1950],
]

describe('ConfusionMatrix', () => {
  it('renders raw counts with actual rows and predicted columns', () => {
    render(
      <ConfusionMatrix
        matrix={matrix}
        labels={['NON_AF', 'AFIB']}
        dataset="MIT-BIH AFDB"
        sampleCount={6086}
        unit="rhythm windows"
      />,
    )

    expect(screen.getByText('Confusion matrix')).toBeInTheDocument()
    expect(screen.getByText(/MIT-BIH AFDB · 6,086 rhythm windows/)).toBeInTheDocument()
    expect(screen.getByText('3,474')).toBeInTheDocument()
    expect(screen.getByText('1,950')).toBeInTheDocument()
    expect(screen.getByText('557')).toBeInTheDocument()
    expect(screen.getByText('105')).toBeInTheDocument()
    expect(
      screen.getByText('Actual class (rows) against predicted class (columns)'),
    ).toBeInTheDocument()
  })

  it('normalizes by actual-class row total, not by the whole matrix', async () => {
    const user = userEvent.setup()
    render(
      <ConfusionMatrix
        matrix={matrix}
        labels={['NON_AF', 'AFIB']}
        sampleCount={6086}
      />,
    )

    await user.click(screen.getByRole('button', { name: 'Show row %' }))

    // 3474 / (3474 + 105) = 97.1 %, 1950 / (557 + 1950) = 77.8 %.
    expect(screen.getByText('97.1%')).toBeInTheDocument()
    expect(screen.getByText('77.8%')).toBeInTheDocument()
    expect(screen.getByText(/Percentages are of each actual-class row/i)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Show counts' }))
    expect(screen.getByText('3,474')).toBeInTheDocument()
  })
})
