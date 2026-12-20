// Who may hold a provider's credentials in a scope -- the lines every provider card draws, on
// Settings › AI providers, a project's Settings › AI and the connect dialog alike. A workspace on
// this computer holds "Only me" keys; a team workspace's are the team's. A project adds its own
// line ("This project").
import { SERVER_PLACEHOLDER } from './server/placeholders'
import { useSavedTarget } from './target'
import type { ProviderTarget } from './target'
import type { Holder } from './holderParts'


export interface WorkspaceHolders {
  holders: Holder[]
  /** The workspace's name for its sentences ('the workspace' until known). */
  ws: string
  /** Known yet: the workspace's name. */
  named: string
  local: ProviderTarget | null
}

/** The workspace's line. `app`: a workspace on this computer (Only me), else the team's. */
export function useWorkspaceHolders(workspaceId: number | null, app: boolean, workspaceName: string): WorkspaceHolders {
  const local = useSavedTarget(workspaceId !== null ? { workspaceId } : null)
  const named = workspaceName
  const ws = named || 'the workspace'
  const holders: Holder[] = []
  if (workspaceId === null) return { holders, ws, named, local }
  if (local) {
    holders.push(app
      ? { who: 'mine', target: local, personal: true, server: { workspaceId }, locked: '', stale: '', unknown: false }
      : { who: 'team', target: local, personal: false, server: { workspaceId }, locked: '', stale: '', unknown: false })
  }
  return { holders, ws, named, local }
}

/** A project's own line. `local`: it runs on this computer. */
export function projectHolder(projectId: number, target: ProviderTarget, local: boolean): Holder {
  return { who: 'project', target, personal: true, server: projectId, locked: '', stale: '', unknown: false,
    placeholder: SERVER_PLACEHOLDER[local ? 'local' : 'cloud'] }
}

/** The create wizard's line: what it holds until Create seals it on the new project. */
export function draftHolder(target: ProviderTarget, local: boolean, toWorkspace = false): Holder {
  return { who: 'project', target, personal: local, server: 0, locked: '', stale: '', unknown: false,
    shown: toWorkspace ? (local ? 'mine' : 'team') : 'project' }
}
