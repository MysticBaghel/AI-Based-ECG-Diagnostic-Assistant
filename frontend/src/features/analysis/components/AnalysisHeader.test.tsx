import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { AnalysisHeader } from './AnalysisHeader'
import { baseAnalysis, makeAnalysis } from './analysisFixture'
import type { Session } from '@/shared/types'

const session: Session = {
  id: '11111111-1111-4111-8111-111111111111',
  patient: 1,
  patient_name: 'Demo Patient',
  patient_code: 'PT-DEMO01',
  device: 'device',
  device_name: 'In-Site Simulator',
  started_by: 1,
  start_time: '2026-12-06T10:00:00Z',
  end_time: '2026-12-06T10:01:00Z',
  duration_seconds: 60,
  status: 'completed',
  sample_rate_hz: 250,
  notes: '',
  analysis: null,
  analysis_status: 'completed',
  report_count: 0,
  latest_report_id: null,
}

describe('AnalysisHeader', () => {
  it('shows the gate toggle for a simulation recording and reports changes', async () => {
    const user = userEvent.setup()
    const onGateChange = vi.fn()
    render(
      <AnalysisHeader
        session={session}
        analysis={makeAnalysis()}
        busy={null}
        showGateToggle
        applyQualityGate
        onGateChange={onGateChange}
        onDownload={() => {}}
        onRerun={() => {}}
      />,
    )

    const toggle = screen.getByRole('checkbox', {
      name: /enable signal quality assessment/i,
    })
    expect(toggle).toBeChecked()
    await user.click(toggle)
    expect(onGateChange).toHaveBeenCalledWith(false)
  })

  it('labels an ungated run as research mode', () => {
    render(
      <AnalysisHeader
        session={session}
        analysis={{ ...baseAnalysis, analysis_mode: 'research_ungated' }}
        busy={null}
        showGateToggle
        applyQualityGate={false}
        onGateChange={() => {}}
        onDownload={() => {}}
        onRerun={() => {}}
      />,
    )

    expect(screen.getByText('Experimental')).toBeInTheDocument()
  })

  it('keeps the gate mandatory for a device recording', () => {
    render(
      <AnalysisHeader
        session={{ ...session, device_name: 'AD8232' }}
        analysis={makeAnalysis()}
        busy={null}
        showGateToggle={false}
        applyQualityGate
        onGateChange={() => {}}
        onDownload={() => {}}
        onRerun={() => {}}
      />,
    )

    expect(
      screen.queryByRole('checkbox', { name: /enable signal quality assessment/i }),
    ).not.toBeInTheDocument()
  })
})
