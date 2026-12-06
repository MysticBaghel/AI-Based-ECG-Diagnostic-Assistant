import { NavLink } from 'react-router-dom'

import { Icon } from '@/shared/icons/Icon'
import { NAV, isNavActive } from './nav'

export function Sidebar({ pathname }: { pathname: string }) {
  return (
    <aside className="sidebar">
      <NavLink to="/" className="brand" aria-label="PulseTrace ECG dashboard">
        <span className="brand__mark">
          <Icon name="pulse" size={24} />
        </span>
        <span className="brand__text">
          <strong>PulseTrace ECG</strong>
        </span>
      </NavLink>

      <nav className="nav" aria-label="Main navigation">
        {NAV.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.exact}
            className={`nav-link${isNavActive(item, pathname) ? ' nav-link--active' : ''}`}
          >
            <Icon name={item.icon} size={18} />
            <span>{item.label}</span>
          </NavLink>
        ))}
      </nav>

      <div className="sidebar__note">
        <Icon name="shield" size={15} />
        <span>Screening aid. Not a medical diagnosis.</span>
      </div>
    </aside>
  )
}
