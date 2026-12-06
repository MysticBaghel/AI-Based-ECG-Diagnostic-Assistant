import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { ModelEvaluation } from './ModelEvaluation'
import { evaluationFixture } from './analysisFixture'

const unavailableRecording = {
  available: false,
  reason: 'Recording-specific evaluation unavailable — ground truth annotations required.',
  models: {},
}

describe('ModelEvaluation', () => {
  it('shows the verified held-out matrix and metrics for a binary model', () => {
    render(
      <ModelEvaluation
        evaluation={evaluationFixture}
        recordingEvaluation={unavailableRecording}
      />,
    )

    expect(screen.getByText('MIT-BIH AFDB')).toBeInTheDocument()
    expect(screen.getByText('Confusion matrix')).toBeInTheDocument()
    expect(screen.getByText('3,474')).toBeInTheDocument()
    expect(screen.getByText('77.8%')).toBeInTheDocument()
    expect(screen.getByText('0.978')).toBeInTheDocument()
  })

  it('does not invent a PTB-XL confusion matrix', async () => {
    const user = userEvent.setup()
    render(
      <ModelEvaluation
        evaluation={evaluationFixture}
        recordingEvaluation={unavailableRecording}
      />,
    )

    await user.click(screen.getByRole('tab', { name: 'PTB-XL morphology' }))

    expect(screen.getByText(/Confusion matrix unavailable/i)).toBeInTheDocument()
    expect(screen.getAllByText(/did not export test predictions/i).length).toBeGreaterThan(0)
    expect(screen.getByText('One-vs-rest metrics exported for the deployed PTB-XL model')).toBeInTheDocument()
    expect(screen.getByText('0.830')).toBeInTheDocument()
  })

  it('states clearly when recording-specific evaluation is unavailable', async () => {
    const user = userEvent.setup()
    render(
      <ModelEvaluation
        evaluation={evaluationFixture}
        recordingEvaluation={unavailableRecording}
      />,
    )

    await user.click(screen.getByRole('tab', { name: 'This recording' }))

    expect(
      screen.getAllByText(/Recording-specific evaluation unavailable/i).length,
    ).toBeGreaterThan(0)
    expect(
      screen.getAllByText(/ground truth annotations required/i).length,
    ).toBeGreaterThan(0)
  })
})

describe('ModelEvaluation without historical data', () => {
  it('says the evaluation is unavailable instead of showing an empty matrix', () => {
    render(
      <ModelEvaluation
        evaluation={{ available: false, reason: 'Evaluation file missing.', models: {} }}
        recordingEvaluation={null}
      />,
    )

    expect(screen.getByText('unavailable')).toBeInTheDocument()
    expect(screen.getByText('Evaluation file missing.')).toBeInTheDocument()
  })
})
