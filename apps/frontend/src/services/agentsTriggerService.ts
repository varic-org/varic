import api from './axios'
import type { AgentTrigger, TriggerInput, TriggerFire, SlackConnection, TriggerConfig, RouterVia } from './agentsTriggerTypes'

/** Whose Slack: a project's (its own, else its workspace's), or the workspace's. */
export type SlackScope = { project_id: number } | { workspace_id: number }

export const agentsTriggerService = {
  manifest: (): Promise<unknown> => api.get('/api/agents/slack/manifest/').then(r => r.data),
  list: (): Promise<AgentTrigger[]> => api.get(`/api/agents/triggers/`).then(r => r.data),
  create: (body: TriggerInput): Promise<AgentTrigger> => api.post(`/api/agents/triggers/`, body).then(r => r.data),
  update: (id: number, body: Partial<TriggerInput>): Promise<AgentTrigger> =>
    api.patch(`/api/agents/triggers/${id}/`, body).then(r => r.data),
  remove: (id: number): Promise<void> => api.delete(`/api/agents/triggers/${id}/`).then(() => undefined),
  test: (id: number, payload?: unknown): Promise<{ turn_id: number }> =>
    api.post(`/api/agents/triggers/${id}/test/`, payload === undefined ? {} : { payload }).then(r => r.data),
  newUrl: (id: number): Promise<{ url: string }> => api.post(`/api/agents/triggers/${id}/url/`).then(r => r.data),
  tryRouter: (agentId: number, config: TriggerConfig, message: string): Promise<{ route: number | null; confidence: number; model: string; via: RouterVia }> =>
    api.post(`/api/agents/triggers/router/try/`, { agent_id: agentId, config, message }, { timeout: 180000 }).then(r => r.data),
  fires: (): Promise<TriggerFire[]> => api.get(`/api/agents/triggers/fires/`, { params: { limit: 50 } }).then(r => r.data),
  slack: (scope: SlackScope): Promise<SlackConnection> =>
    api.get(`/api/agents/slack/`, { params: scope }).then(r => r.data),
  /** On this computer: its own Slack app's tokens; both blank disconnects. */
  connectSlack: (scope: SlackScope, bot: string, app: string): Promise<SlackConnection> =>
    api.put(`/api/agents/slack/`, { bot, app }, { params: scope }).then(r => r.data),
}
