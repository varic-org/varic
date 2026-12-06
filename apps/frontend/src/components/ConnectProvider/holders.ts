// Who may hold a provider's credentials in a scope -- the lines every provider card draws, on
// Settings › AI providers, a project's Settings › AI and the connect dialog alike. In the app the
// workspace has two: "Everyone in <ws>" (the team's, on the Varic server, through the shell) and
// "Only me" (this computer's). On the web the workspace's own rows ARE the team's. A project adds
// its own line ("This project").
import { useCloudAccount } from '../../auth/useCloudAccount'
import { SERVER_PLACEHOLDER } from './server/placeholders'
import { useSavedTarget } from './target'
import type { ProviderTarget } from './target'
import { useTeamTarget } from './teamTarget'
import type { TeamTarget } from './teamTarget'
import type { Holder } from './holderParts'

const hhmm = (iso: string) => new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })

export interface WorkspaceHolders {
  holders: Holder[]
  /** The workspace's name for the team's sentences ('the workspace' until known). */
  ws: string
  /** Known yet: the team's name, or this computer's on the web. */
  named: string
  local: ProviderTarget | null
  team: TeamTarget | null
}

/** The workspace's lines. `app`: the desktop app's own page (both lines), else the team's alone. */
export function useWorkspaceHolders(workspaceId: number | null, app: boolean, workspaceName: string): WorkspaceHolders {
  const local = useSavedTarget(workspaceId !== null ? { workspaceId } : null)
  const team = useTeamTarget(app ? workspaceId : null)
  const named = teamName(app, team, useCloudAccount(), workspaceName)
  const ws = named || 'the workspace'
  const holders: Holder[] = []
  if (workspaceId === null) return { holders, ws, named, local, team }
  if (team) holders.push(teamHolder(team))
  if (local) {
    holders.push(app
      ? { who: 'mine', target: local, personal: true, server: { workspaceId }, locked: '', stale: '', unknown: false }
      : { who: 'team', target: local, personal: false, server: { workspaceId }, locked: '', stale: '', unknown: false })
  }
  return { holders, ws, named, local, team }
}

/** The team's line in the app. `locked`: why it cannot be changed from where it is drawn. */
export function teamHolder(team: TeamTarget, locked = ''): Holder {
  return { who: 'team', target: team, personal: false, server: { team: team.hosted ?? 0 },
    locked: locked || (team.offline ? 'Back online to change team keys.' : ''), stale: team.offline && team.at ? `last seen ${hhmm(team.at)}` : '',
    unknown: !!team.offline && !team.known }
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

/** THE team's name. In the app the team is the HOSTED workspace: its name from the team's read,
 *  else the hosted account's -- never this computer's own record of it ('' until one is known:
 *  a placeholder, not a guess). On the web, the workspace's own. */
export function teamName(app: boolean, team: { workspace?: string } | null, account: { workspace?: string } | null, workspaceName: string): string {
  return app ? team?.workspace || account?.workspace || '' : workspaceName
}

/** The team's name where no holder lines are drawn (Settings › Harness). */
export function useTeamName(workspaceId: number | null, app: boolean, workspaceName: string): string {
  return teamName(app, useTeamTarget(app ? workspaceId : null), useCloudAccount(), workspaceName)
}

export { hhmm }
