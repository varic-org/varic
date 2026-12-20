import { useEffect, useState } from 'react'
import { devtoolsService } from '../services'
import type { Workspace } from '../services/devtoolsService'
import { WORKSPACES_CHANGED, pickActiveWorkspace } from '../utils/activeWorkspace'

/** The workspace the person is in now: undefined while it is first read, null when there is
 *  none. Read again in place when it is renamed here or the desktop shell says it changed. */
export function useActiveWorkspace(): Workspace | null | undefined {
  const [ws, setWs] = useState<Workspace | null>()
  useEffect(() => {
    let live = true
    const read = () => {
      devtoolsService.listWorkspaces()
        .then(all => { if (live) setWs(pickActiveWorkspace(all) ?? null) })
        .catch(() => { if (live) setWs(null) })
    }
    read()
    window.addEventListener(WORKSPACES_CHANGED, read)
    const off = window.varic?.onCloudChanged?.(read)
    return () => { live = false; window.removeEventListener(WORKSPACES_CHANGED, read); off?.() }
  }, [])
  return ws
}

export function useActiveWorkspaceId(): number | null | undefined {
  const ws = useActiveWorkspace()
  return ws === undefined ? undefined : ws?.id ?? null
}
