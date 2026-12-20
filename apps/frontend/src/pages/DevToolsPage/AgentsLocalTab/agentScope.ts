import type { AgentScope } from '../../../services/agentsLocalTypes'

/** Where this page's agents run: the workspace's kind, never the agent's own choice. */
export type Runs = 'cloud' | 'computer'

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
