import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { HeaderStrip, laterGet, laterSet } from './HeaderStrip'
import { devtoolsService } from '../services'
import { boxesApi } from '../services/devtoolsService/boxesApi'
import { pickActiveWorkspace } from '../utils/activeWorkspace'
import { canAdminBoxes, workersBehindBanner } from '../pages/DevToolsPage/Onboarding/onboardingState'

type Banner = NonNullable<ReturnType<typeof workersBehindBanner>>

const LATER = 'varic:workers-behind-later'
const EVERY_MS = 5 * 60_000

// A server update (`varic update`, or a release on a hosted server) does not reach the
// workspace's workers: each keeps its release until it is reinstalled. Said on every signed-in
// page, under the header, while any worker is on another release — not only in Settings › Worker,
// where nobody looks after an update. "Later" hides it for this session, until the server or the
// set of workers behind changes.
export function WorkersBehindBanner() {
  const navigate = useNavigate()
  const [banner, setBanner] = useState<Banner | null>(null)
  const [later, setLater] = useState<string | null>(() => laterGet(LATER))

  useEffect(() => {
    let live = true
    const read = async () => {
      try {
        const workspaces = await devtoolsService.listWorkspaces()
        const ws = pickActiveWorkspace(workspaces)
        if (!ws) { if (live) setBanner(null); return }
        const boxes = await boxesApi.listBoxes(ws.id)
        if (live) setBanner(workersBehindBanner(boxes, canAdminBoxes(workspaces, ws.id)))
      } catch { /* signed out or offline: say nothing rather than something stale */ }
    }
    read()
    const t = window.setInterval(read, EVERY_MS)
    return () => { live = false; window.clearInterval(t) }
  }, [])

  if (!banner || banner.key === later) return null
  return (
    <HeaderStrip
      tone={banner.strong ? 'danger' : 'warning'}
      text={banner.text}
      onLater={() => { laterSet(LATER, banner.key); setLater(banner.key) }}
      action={banner.action ? { label: banner.action, onClick: () => navigate('/devtools?tab=runner') } : null}
    />
  )
}
