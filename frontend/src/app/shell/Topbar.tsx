import { GlobalSearch } from './GlobalSearch'
import { pageTitle } from './nav'
import { Notifications } from './Notifications'
import { UserMenu } from './UserMenu'

export function Topbar({ pathname }: { pathname: string }) {
  return (
    <header className="topbar">
      <GlobalSearch />
      <span className="topbar__page">{pageTitle(pathname)}</span>

      <div className="topbar__right">
        <Notifications />
        <UserMenu />
      </div>
    </header>
  )
}
