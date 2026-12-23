import api from './axios'
import type { AgentTrigger, TriggerInput, TriggerFire, SlackConnection, TriggerConfig, RouterVia } from './agentsTriggerTypes'

/** Whose Slack: a project's (its own, else its workspace's), or the workspace's. */
/** `{}`: the active workspace -- what the app's own page has, which knows no workspace id. */
export type SlackScope = { project_id: number } | { workspace_id: number } | Record<string, never>

export const agentsTriggerService = {
  manifest: (): Promise<unknown> => api.get('/api/agents/slack/manifest/').then(r => r.data),
  /** Of `workspaceId`, else the session's active one, which every browser tab shares. */
  list: (workspaceId?: number | null): Promise<AgentTrigger[]> =>
    api.get(`/api/agents/triggers/`, { params: { workspace_id: workspaceId ?? undefined } }).then(r => r.data),
  create: (body: TriggerInput): Promise<AgentTrigger> => api.post(`/api/agents/triggers/`, body).then(r => r.data),
  update: (id: number, body: Partial<TriggerInput>): Promise<AgentTrigger> =>
    api.patch(`/api/agents/triggers/${id}/`, body).then(r => r.data),
  remove: (id: number): Promise<void> => api.delete(`/api/agents/triggers/${id}/`).then(() => undefined),
  test: (id: number, payload?: unknown): Promise<{ turn_id: number }> =>
    api.post(`/api/agents/triggers/${id}/test/`, payload === undefined ? {} : { payload }).then(r => r.data),
  /** A person starts a webhook trigger's run, its prompt filled from `inputs` (field -> text). */
  runWith: (id: number, inputs: Record<string, string>): Promise<{ turn_id: number }> =>
    api.post(`/api/agents/triggers/${id}/run/`, { inputs }).then(r => r.data),
  newUrl: (id: number): Promise<{ url: string }> => api.post(`/api/agents/triggers/${id}/url/`).then(r => r.data),
  tryRouter: (agentId: number, config: TriggerConfig, message: string): Promise<{ route: number | null; confidence: number; model: string; via: RouterVia }> =>
    api.post(`/api/agents/triggers/router/try/`, { agent_id: agentId, config, message }, { timeout: 180000 }).then(r => r.data),
  fires: (workspaceId?: number | null): Promise<TriggerFire[]> =>
    api.get(`/api/agents/triggers/fires/`, { params: { limit: 50, workspace_id: workspaceId ?? undefined } }).then(r => r.data),
  /** From the database alone; `channels` also asks Slack which channels the bot is in (kept a
   *  few minutes server-side; `fresh` asks now). */
  slack: (scope: SlackScope, list?: { channels: true; fresh?: boolean }): Promise<SlackConnection> =>
    api.get(`/api/agents/slack/`, { params: { ...scope, ...list } }).then(r => r.data),
  /** The workspace's own Slack app (this backend's kind): both tokens; both blank disconnects.
   *  A refusal is a 400 carrying a `SlackRefusal`. */
  connectSlack: (scope: SlackScope, bot: string, app: string, approvers?: string): Promise<SlackConnection> =>
    api.put(`/api/agents/slack/`, { bot, app, ...(approvers !== undefined && { approvers }) },
      { params: scope }).then(r => r.data),
  slackApprovers: (scope: SlackScope, approvers: string): Promise<SlackConnection> =>
    api.put(`/api/agents/slack/approvers/`, { approvers }, { params: scope }).then(r => r.data),
}
