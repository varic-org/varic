// Around the workspace's pages (App.tsx): the first-launch page in their place, or them with the
// popup that is due. The banner is mounted by the header.
import { Outlet } from 'react-router-dom'
import { TeamPopup } from './Popup'
import { Welcome } from './Welcome'
import { useNudges } from './store'

export default function TeamNudge() {
  const { welcome, popup } = useNudges()
  if (welcome === undefined) return null
  if (welcome) return <Welcome />
  return <><Outlet />{popup !== null && <TeamPopup n={popup} />}</>
}
