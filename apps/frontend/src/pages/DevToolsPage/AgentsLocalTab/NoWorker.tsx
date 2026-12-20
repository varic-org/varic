// A team workspace's agent with no project runs on the workspace's workers; with none, the way to
// add one. A personal workspace runs its agents on this computer, so it never shows.
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button } from '@varic/ui'
import { onBox } from '../../../services/agentsLocalService'
import { boxesApi } from '../../../services/devtoolsService/boxesApi'

export const NO_WORKER = 'No worker yet — add one in Workers'
export const WORKERS_PATH = '/devtools?tab=runner'

export function NoWorker({ workspaceId }: { workspaceId: number | null }) {
  const navigate = useNavigate()
  const [none, setNone] = useState(false)
  useEffect(() => {
    if (workspaceId === null || !onBox()) return
    let live = true
    boxesApi.listBoxes(workspaceId).then(b => { if (live) setNone(!b.length) }).catch(() => {})
    return () => { live = false }
  }, [workspaceId])
  return none ? <Button variant="link" size="sm" fontSize="12.5px" color="warning.solid" onClick={() => navigate(WORKERS_PATH)}>{NO_WORKER}</Button> : null
}
