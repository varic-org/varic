import { useEffect } from 'react'
import { devtoolsService } from '../../services'
import { cloudListState } from '../../utils/cloudProjects'
import { landingTab, workspaceHref } from './tabs'
import type { NavigateFunction } from 'react-router-dom'

/** Sends an address that names nothing to the workspace's landing (R556): Projects once the
 *  workspace has a project, AI Chat until then. Counted across the ONE list the desktop app
 *  shows — its own projects and the signed-in cloud workspace's; the cloud window and the web
 *  have no cloud door, so there it is that server's projects alone. A failed read counts as
 *  none. If the user picks a tab first, the address is no longer a landing and this stands down. */
export function useWorkspaceLanding(atLanding: boolean, navigate: NavigateFunction) {
  useEffect(() => {
    if (!atLanding) return
    let live = true
    const cloud = window.varic?.cloudProjects
    Promise.all([
      devtoolsService.listProjects().then(p => p.length, () => 0),
      cloud ? cloud().then(cloudListState, () => cloudListState(null))
        .then(s => (s.kind === 'ready' ? s.projects.length : 0)) : 0,
    ]).then(([local, remote]) => {
      const tab = landingTab(local + remote)
      if (live && tab) navigate(workspaceHref(tab), { replace: true })
    })
    return () => { live = false }
  }, [atLanding, navigate])
}
