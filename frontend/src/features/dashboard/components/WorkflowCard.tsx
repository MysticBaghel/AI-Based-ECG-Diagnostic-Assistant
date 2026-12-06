import { Fragment } from 'react'
import { Link } from 'react-router-dom'

import { Icon, type IconName } from '@/shared/icons/Icon'

const STEPS: { label: string; to: string; icon: IconName }[] = [
  { label: 'Select Patient', to: '/patients', icon: 'user' },
  { label: 'Record ECG', to: '/monitor', icon: 'pulse' },
  { label: 'Analyse', to: '/monitor', icon: 'activity' },
  { label: 'View Report', to: '/reports', icon: 'file-text' },
]

export function WorkflowCard() {
  return (
    <section className="panel workflow-panel">
      <div className="workflow">
        {STEPS.map((step, index) => (
          <Fragment key={step.label}>
            <Link to={step.to} className="workflow__step">
              <span className="workflow__icon">
                <Icon name={step.icon} size={19} />
              </span>
              <span className="workflow__label">{step.label}</span>
            </Link>
            {index < STEPS.length - 1 && (
              <span className="workflow__arrow" aria-hidden="true">
                <Icon name="arrow-right" size={18} />
              </span>
            )}
          </Fragment>
        ))}

        <Link to="/patients" className="button button--primary workflow__cta">
          <Icon name="plus" size={16} />
          New Recording
        </Link>
      </div>
    </section>
  )
}
