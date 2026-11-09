import { useCallback, useEffect, useState } from 'react'
import type { Project } from '../../services/devtoolsService'
import { cloudListState } from '../../utils/cloudProjects'
import type { CloudList } from '../../utils/cloudProjects'

/** The hosted server's projects, read through the desktop shell. A re-read keeps what is on
 *  screen until the new answer lands, so the list never flickers; `loading` is only ever the
 *  first read. Re-read whenever the shell says the hosted side changed. */
export function useCloudProjects(): { cloud: CloudList<Project>; reload: () => void } {
  const bridge = typeof window === 'undefined' ? undefined : window.varic
  const [cloud, setCloud] = useState<CloudList<Project>>(bridge?.cloudProjects ? { kind: 'loading' } : { kind: 'none' })

  const reload = useCallback(() => {
    if (!bridge?.cloudProjects) return
    bridge.cloudProjects()
      .then(answer => setCloud(cloudListState(answer)))
      .catch(() => setCloud(cloudListState(null)))
  }, [bridge])

  useEffect(() => {
    reload()
    return bridge?.onCloudChanged?.(reload)
  }, [bridge, reload])

  return { cloud, reload }
}
