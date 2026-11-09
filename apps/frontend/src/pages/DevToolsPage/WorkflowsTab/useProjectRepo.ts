// The project's repository — `Project.github_repo`, the one record of it (R177 v2). The
// GitHub connection is the workspace's (R617) and names no project's repo, so a pasted-URL
// mismatch check reads the project. Unknown ('') turns that check off; it never blocks a run.
import { useEffect, useState } from 'react'
import { devtoolsService } from '../../../services/devtoolsService'

export function useProjectRepo(projectId: number): string {
  const [repo, setRepo] = useState('')
  useEffect(() => {
    let live = true
    devtoolsService.getProject(projectId)
      .then(p => { if (live) setRepo(p.github_repo ?? '') })
      .catch(() => {})
    return () => { live = false }
  }, [projectId])
  return repo
}
