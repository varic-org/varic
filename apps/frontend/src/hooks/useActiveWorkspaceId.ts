import { useEffect, useState } from 'react'
import { devtoolsService } from '../services'
import type { Workspace } from '../services/devtoolsService'
import { pickActiveWorkspace } from '../utils/activeWorkspace'

/** The workspace the person is in now: undefined while it is first read, null when there is
 *  none. Read again in place when the desktop shell says the workspace changed. */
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
    const off = window.varic?.onCloudChanged?.(read)
    return () => { live = false; off?.() }
  }, [])
  return ws
}

export function useActiveWorkspaceId(): number | null | undefined {
  const ws = useActiveWorkspace()
  return ws === undefined ? undefined : ws?.id ?? null
}
