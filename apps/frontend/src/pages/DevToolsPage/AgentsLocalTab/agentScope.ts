import type { AgentScope } from '../../../services/agentsLocalTypes'
import type { Project } from '../../../services/devtoolsService'

interface Placed { project_id: number | null; workspace_id?: number | null; box_id?: number | null }

/** Where `a` runs: its project, else its workspace on its "Runs on" box. */
export function agentScope(a: Placed): AgentScope {
  return a.project_id !== null ? { project_id: a.project_id } : { workspace_id: a.workspace_id ?? null, box_id: a.box_id ?? null }
}

/** One cache key per place an agent can run. */
export const scopeKey = (s: AgentScope) => 'project_id' in s ? `p${s.project_id}` : `w${s.workspace_id ?? ''}:${s.box_id ?? ''}`

/** The tab cache's key for one agent's `what`, its place first so two places' ids never share one. */
export const agentKey = (what: string, a: Placed & { id: number }) => `${what}:${scopeKey(agentScope(a))}:${a.id}`

/** The tab cache's key for a place's AI accounts. */
export const providersKey = (s: AgentScope) => `providers:${scopeKey(s)}`

/** Where its AI accounts are managed: the project's Settings, else the workspace's. */
export const providersHref = (s: AgentScope) => 'project_id' in s
  ? `/devtools?project_id=${s.project_id}&tab=settings&section=providers` : '/devtools?tab=settings&section=providers'

/** The projects of workspace `wsId` an agent made here may work on: on this computer its local
 *  projects, in the cloud (`cloud`) its cloud ones; `keep` is one it already has. */
export const placeable = <P extends Pick<Project, 'id' | 'workspace_id' | 'execution_mode'>>(ps: P[], wsId: number | null, cloud: boolean, keep = 0) =>
  ps.filter(p => (wsId === null || !p.workspace_id || p.workspace_id === wsId)
    && (p.id === keep || (cloud ? p.execution_mode !== 'local' : p.execution_mode === 'local')))
