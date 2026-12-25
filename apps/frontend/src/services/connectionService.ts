import api from './axios'

export * from './connectionTypes'
import type {
  Connection, ConnectionAccess, ConnectionAccessIn, ConnectionIn, SignInStart, SignInStartIn, SignInStatusOut,
} from './connectionTypes'
import { isWorkspaceScope } from './devtoolsService/chatTypes'
import type { ChatScope } from './devtoolsService/chatTypes'

const BASE = '/api/agent/workflow/connections'

/** Where connections are listed or made: a project (its own rows and its workspace's), or the
 *  workspace. A new one always lands on the workspace — integrations connect once. */
export type ConnectionScope = ChatScope
export const scopeParams = (scope: ConnectionScope) =>
  (isWorkspaceScope(scope) ? { workspace_id: scope.workspaceId } : { project_id: scope })

export const connectionService = {
  list: (scope: ConnectionScope, integration?: string): Promise<Connection[]> =>
    api.get(`${BASE}/`, { params: { ...scopeParams(scope), ...(integration ? { integration } : {}) } })
      .then(r => r.data as Connection[]),

  create: (payload: ConnectionIn): Promise<Connection> =>
    api.post(`${BASE}/`, payload).then(r => r.data as Connection),

  update: (connId: number, payload: ConnectionIn): Promise<Connection> =>
    api.put(`${BASE}/${connId}/`, payload).then(r => r.data as Connection),

  // project_id scopes the delete to the owning project on the local orchestrator (the cloud
  // backend ignores it).
  remove: (connId: number, projectId?: number): Promise<void> =>
    api.delete(`${BASE}/${connId}/`, { params: projectId ? { project_id: projectId } : {} }).then(() => undefined),

  // Ask the vendor whether this connection's secret actually works, and stamp the answer
  // ONTO THE ROW (`validated_at` / `validation_error` / `token_scopes` in `public_config`).
  // Validation state has to travel with the secret: a gate reading "is set" off one record
  // and "was validated" off another is the two-store defect wearing a different hat.
  validate: (connId: number, projectId?: number): Promise<Connection> =>
    api.post(`${BASE}/${connId}/validate/`, {}, { params: projectId ? { project_id: projectId } : {} })
      .then(r => r.data as Connection),

  // Turn a connection off, or back on. ITS OWN ROUTE on both planes, never a field on the
  // PUT: a PUT replaces the vendor config, so a toggle would have to resend a host and a
  // port it does not hold, and a form save that omitted the field would turn the connection
  // back on. Turning off keeps the address, the config and the secret — `remove` is what
  // destroys the secret.
  setEnabled: (connId: number, enabled: boolean, projectId?: number): Promise<Connection> =>
    api.post(`${BASE}/${connId}/enabled/`, { enabled },
      { params: projectId ? { project_id: projectId } : {} })
      .then(r => r.data as Connection),

  // R293. Addressed to the LOSING row — it is the one carrying `conflict_winner_id`, so it
  // is the only one of the pair that can find its partner. `winner_id` is the row the user
  // chose to keep; the other one's secret is destroyed, which is why the caller confirms.
  resolveConflict: (connId: number, winnerId: number, projectId?: number): Promise<Connection> =>
    api.post(`${BASE}/${connId}/resolve-conflict/`, { winner_id: winnerId },
      { params: projectId ? { project_id: projectId } : {} })
      .then(r => r.data as Connection),

  // Connect with sign-in (docs/CONTRACT.md M1–M6): the server makes the row if there is none
  // and answers the vendor's page to send the browser to; the row polls `signInStatus`.
  access: (connId: number): Promise<ConnectionAccess> =>
    api.get(`${BASE}/${connId}/access/`).then(r => r.data as ConnectionAccess),
  setAccess: (connId: number, body: ConnectionAccessIn): Promise<ConnectionAccess> =>
    api.put(`${BASE}/${connId}/access/`, body).then(r => r.data as ConnectionAccess),

  signInStart: (body: SignInStartIn): Promise<SignInStart> =>
    api.post(`${BASE}/oauth/start/`, body).then(r => r.data as SignInStart),
  signInStatus: (connId: number): Promise<SignInStatusOut> =>
    api.get(`${BASE}/${connId}/oauth/status/`).then(r => r.data as SignInStatusOut),
  signOut: (connId: number): Promise<SignInStatusOut> =>
    api.post(`${BASE}/${connId}/oauth/disconnect/`, {}).then(r => r.data as SignInStatusOut),
  signInCancel: (connId: number): Promise<SignInStatusOut> =>
    api.post(`${BASE}/${connId}/oauth/cancel/`, {}).then(r => r.data as SignInStatusOut),
  /** The callback again, for a system browser that had to sign in here first (/sign-in/finish):
   *  only the four keys the vendor sent, then `resumed=1` so a second detour is refused. */
  signInResumeUrl: (search: string): string => {
    const from = new URLSearchParams(search)
    const q = new URLSearchParams()
    for (const k of ['code', 'state', 'iss', 'error']) { const v = from.get(k); if (v) q.set(k, v) }
    q.set('resumed', '1')
    return `${BASE}/oauth/callback/?${q.toString()}`
  },
  /** Whether the server at `url` answers this backend — dialled the way a step dials it,
   *  with no headers — and how many tools it listed; `reason` is why not. */
  reach: (url: string): Promise<{ reached: boolean, tools: number, reason: string }> =>
    api.post(`${BASE}/address/reach/`, { url }).then(r => ({
      reached: Boolean(r.data?.reached), tools: Number(r.data?.tools) || 0, reason: String(r.data?.reason || ''),
    })),
  /** Whether the server at `url` asks for a sign-in rather than headers. */
  signInProbe: (url: string): Promise<boolean> =>
    api.post(`${BASE}/oauth/probe/`, { url }).then(r => Boolean(r.data?.needs_oauth)),

  // "Add to Slack" OAuth — returns the Slack consent URL to navigate to. 503 if OAuth isn't configured.
  slackOAuthStart: (scope: ConnectionScope): Promise<string> =>
    api.get('/api/agent/workflow/slack/oauth/start/', { params: scopeParams(scope) }).then(r => r.data.url as string),
}
