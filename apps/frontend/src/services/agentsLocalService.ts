import api from './axios'
import { isAppBackendHost } from '../utils/runnerStatus'
import type {
  AgentBrowserStatus, AgentIssueTools, AgentSession, AgentInput, LocalAgent, AgentTurn, AgentSteps, AgentsHealth, AgentProvider, TurnSettings, AgentMessage, SentMessage,
  SandboxStatus, WorkspaceKeys, TurnCheckpoint, KeptWork, AgentMemory, AgentScope, AgentUsageReport, AgentTemplate, TemplateCreateBody, TemplateCreated, AgentGithubRepos, SourceRow,
  Approvals,
} from './agentsLocalTypes'

export const onBox = () => !isAppBackendHost()

export interface ChatGptLogin { login_id: string; url: string; code: string }
export interface ChatGptLoginState { state: 'pending' | 'done' | 'failed' | 'expired'; account?: string; error?: string }

export const agentsLocalService = {
  chatgptLogin: (projectId: number): Promise<ChatGptLogin> =>
    api.post('/api/agents/chatgpt/login/', null, { params: { project_id: projectId } }).then(r => r.data),
  chatgptLoginState: (projectId: number, loginId: string): Promise<ChatGptLoginState> =>
    api.get(`/api/agents/chatgpt/login/${loginId}/`, { params: { project_id: projectId } }).then(r => r.data),
  chatgptSignOut: (projectId: number): Promise<void> =>
    api.delete('/api/agents/chatgpt/', { params: { project_id: projectId } }).then(() => undefined),
  sessions: (id: number, q = ''): Promise<AgentSession[]> =>
    api.get(`/api/agents/${id}/sessions/`, { params: q ? { q } : {} }).then(r => r.data),
  renameChat: (id: number, session: number, title: string): Promise<{ session: number; title: string }> =>
    api.patch(`/api/agents/${id}/sessions/${session}/`, { title }).then(r => r.data),
  deleteChat: (id: number, session: number): Promise<void> =>
    api.delete(`/api/agents/${id}/sessions/${session}/`).then(() => undefined),
  /** Every chat's turns, newest first; `limit` pages it, `before` (a turn id) reads older ones. */
  agentTurns: (id: number, page: { limit?: number; before?: number } = {}): Promise<AgentTurn[]> =>
    api.get(`/api/agents/${id}/turns/`, { params: page }).then(r => r.data),
  sessionTurns: (id: number, session: number): Promise<AgentTurn[]> =>
    api.get(`/api/agents/${id}/turns/`, { params: { session } }).then(r => r.data),
  retryTurn: (id: number): Promise<SentMessage> =>
    api.post(`/api/agents/turns/${id}/retry/`).then(r => r.data),
  /** The chat's messages that wait for its run to end. */
  waiting: (id: number, session: number): Promise<AgentMessage[]> =>
    api.get(`/api/agents/${id}/events/`, { params: { session } }).then(r => r.data),
  takeBack: (eventId: number): Promise<void> =>
    api.delete(`/api/agents/events/${eventId}/`).then(() => undefined),
  /** Of `workspaceId`, else the session's active one, which every browser tab shares. */
  listAgents: (workspaceId?: number | null): Promise<LocalAgent[]> =>
    api.get(`/api/agents/`, { params: { workspace_id: workspaceId ?? undefined } }).then(r => r.data),
  usage: (id: number, days: number, tz: string): Promise<AgentUsageReport> =>
    api.get(`/api/agents/${id}/usage/`, { params: { days, tz } }).then(r => r.data),
  memory: (id: number): Promise<AgentMemory> =>
    api.get(`/api/agents/${id}/memory/`).then(r => r.data),
  /** `text` null removes the file (a skill's SKILL.md removes the skill). */
  editMemory: (id: number, path: string, text: string | null): Promise<AgentMemory> =>
    api.put(`/api/agents/${id}/memory/`, { path, text }).then(r => r.data),
  settleMemory: (id: number, pid: number, approve: boolean): Promise<AgentMemory> =>
    api.post(`/api/agents/${id}/memory/pending/${pid}/`, { approve }).then(r => r.data),
  learn: (id: number, what: string): Promise<{ turn_id: number; session: number }> =>
    api.post(`/api/agents/${id}/learn/`, { what }).then(r => r.data),
  templates: (scope: AgentScope): Promise<AgentTemplate[]> =>
    api.get('/api/agents/templates/', { params: scope }).then(r => r.data),
  /** The sources an agent there may tick; with `agentId`, also the ones that agent holds. */
  sources: (scope: AgentScope, agentId?: number): Promise<SourceRow[]> =>
    api.get('/api/agents/sources/', { params: { ...scope, agent_id: agentId } }).then(r => r.data),
  githubRepos: (scope: AgentScope): Promise<AgentGithubRepos> =>
    api.get('/api/agents/github-repos/', { params: scope }).then(r => r.data),
  createFromTemplate: (body: TemplateCreateBody): Promise<TemplateCreated> =>
    api.post('/api/agents/from-template/', body).then(r => r.data),
  browserStatus: (id: number): Promise<AgentBrowserStatus> =>
    api.get(`/api/agents/${id}/browser/`).then(r => r.data),
  issueTools: (id: number): Promise<AgentIssueTools> =>
    api.get(`/api/agents/${id}/issues/`).then(r => r.data),
  getAgent: (id: number): Promise<LocalAgent> =>
    api.get(`/api/agents/${id}/`).then(r => r.data),
  createAgent: (input: AgentInput): Promise<LocalAgent> =>
    api.post(`/api/agents/`, input).then(r => r.data),
  updateAgent: (id: number, input: Partial<AgentInput>): Promise<LocalAgent> =>
    api.patch(`/api/agents/${id}/`, input).then(r => r.data),
  deleteAgent: (id: number): Promise<KeptWork[]> =>
    api.delete(`/api/agents/${id}/`).then(r => r.data?.kept ?? []),
  /** Deletes a new agent nobody worked on, judged by the server as it deletes. False: it stays. */
  deleteUntouched: (id: number, asMade: LocalAgent): Promise<boolean> =>
    api.post(`/api/agents/${id}/take-back/`, { as_made: asMade }).then(r => r.data?.deleted === true),
  /** No `session` starts a new chat. `settings` apply to this turn only. */
  startTurn: (id: number, prompt: string, session?: number, settings?: TurnSettings, approvals?: Approvals): Promise<SentMessage> =>
    api.post(`/api/agents/${id}/turns/`, {
      prompt, tz: Intl.DateTimeFormat().resolvedOptions().timeZone,
      ...(session !== undefined && { session }), ...(settings && { settings }), ...(approvals && { approvals }),
    }).then(r => r.data),
  steer: (turnId: number, message: string): Promise<{ steered: boolean; turn_id: number | null; event_id: number }> =>
    api.post(`/api/agents/turns/${turnId}/steer/`, { message }).then(r => r.data),
  getTurn: (id: number): Promise<AgentTurn> =>
    api.get(`/api/agents/turns/${id}/`).then(r => r.data),
  getSteps: (id: number, after: number): Promise<AgentSteps> =>
    api.get(`/api/agents/turns/${id}/steps/`, { params: { after } }).then(r => r.data),
  /** One file's unified diff in a chat-built workstream's step. */
  turnChanges: (id: number, path: string): Promise<{ patch: string }> =>
    api.get(`/api/agents/turns/${id}/changes/`, { params: { path } }).then(r => r.data),
  /** Asks for a step's changes to be undone: the workstream's `build.busy` says when it is done. */
  revertTurn: (id: number): Promise<void> =>
    api.post(`/api/agents/turns/${id}/revert/`).then(() => undefined),
  /** All a chat-built workstream changed so far; with `path`, that file's unified diff too. */
  chatChanges: (id: number, session: number, path?: string): Promise<TurnCheckpoint & { patch?: string }> =>
    api.get(`/api/agents/${id}/sessions/${session}/changes/`, { params: { path } }).then(r => r.data),
  /** Asks for a chat-built workstream's steps to be shipped: its `build.busy` says when it is done. */
  shipChat: (id: number, session: number): Promise<void> =>
    api.post(`/api/agents/${id}/sessions/${session}/ship/`).then(() => undefined),
  cancelTurn: (id: number): Promise<void> =>
    api.post(`/api/agents/turns/${id}/cancel/`).then(() => undefined),
  /** A cloud agent is never offered a sign-in: those act on this computer only. */
  providers: (scope: AgentScope): Promise<AgentProvider[]> =>
    api.get(`/api/agents/providers/`, { params: scope }).then(r => (r.data as AgentProvider[]).filter(p => !(onBox() && p.sign_in))),
  health: (): Promise<AgentsHealth> =>
    api.get('/api/agents/health/').then(r => r.data),
  sandbox: (): Promise<SandboxStatus> => api.get('/api/agents/sandbox/').then(r => r.data),
  setupSandbox: (): Promise<SandboxStatus> => api.post('/api/agents/sandbox/setup/').then(r => r.data),
  declineSandbox: (): Promise<SandboxStatus> => api.post('/api/agents/sandbox/decline/').then(r => r.data),
  workspaceKeys: (projectId: number): Promise<WorkspaceKeys> =>
    api.get(`/api/agents/workspace-keys/`, { params: { project_id: projectId } }).then(r => r.data),
  saveWorkspaceKey: (projectId: number, provider: string, key: string): Promise<WorkspaceKeys> =>
    api.put(`/api/agents/workspace-keys/`, { provider, key }, { params: { project_id: projectId } }).then(r => r.data),
  answerApproval: (id: string, decision: 'allow' | 'deny', always = false): Promise<unknown> =>
    api.post(`/api/agents/approvals/${id}/`, { decision, always }).then(r => r.data),
}
