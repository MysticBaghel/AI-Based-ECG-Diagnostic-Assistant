import type { ReactNode } from 'react'

import { Icon, type IconName } from '@/shared/icons/Icon'

export function SectionCard({
  title,
  subtitle,
  actions,
  icon,
  children,
  flush = false,
}: {
  title?: string
  subtitle?: string
  actions?: ReactNode
  icon?: IconName
  children: ReactNode
  flush?: boolean
}) {
  return (
    <section className="panel">
      {(title || actions) && (
        <div className="panel__header">
          {icon && (
            <span className="panel__icon">
              <Icon name={icon} size={18} />
            </span>
          )}
          <div className="panel__heading">
            {title && <h2>{title}</h2>}
            {subtitle && <p>{subtitle}</p>}
          </div>
          {actions && <div className="panel__actions">{actions}</div>}
        </div>
      )}
      <div className={flush ? '' : 'panel__body'}>{children}</div>
    </section>
  )
}
