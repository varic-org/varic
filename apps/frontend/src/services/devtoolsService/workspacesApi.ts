import api from '../axios'
import type { ChatGptLogin, ChatGptLoginState } from '../agentsLocalService'
import type { CredentialCheck } from './credentialTypes'
import { seedCsrf } from './authApi'
import type { InviteBatch, InvitePreview, NamingPreview, NamingTemplates, Workspace, WorkspaceKeys, WorkspaceRoster, WorkspaceSearchResult } from './projectTypes'

/** One holder's harness here: its name, and whether everything it names can run now. */
export interface HeldHarness { id: string; name: string; runnable: boolean }
/** The person's own GitHub on this computer; `state` '' when not connected. */
export interface MyGithub {
  connected: boolean
  state: '' | 'valid' | 'unchecked' | 'invalid' | 'expired' | 'stored'
  /** Why GitHub refused it or, while 'unchecked', what it answered instead of a check; else ''. */
  error: string
}
export interface MyHarness { mine: HeldHarness | null; team: HeldHarness | null; in_use: 'mine' | 'team' | null }

/** Settings › About's network groups (R797). Admin only; anyone else gets 404. */
export const serverNetworkPath = (workspaceId: number) => `/api/devtools/workspaces/${workspaceId}/server-network/`

export interface AllowEntry { cidr: string; except: string[] }

export interface NetworkWorker {
  name: string
  ip: string | null
  source: 'observed' | 'config' | null
  seen_at: string | null
  /** R824: whether its VARIC_PRIVATE_ALLOW is the app server's; null until it has said. */
  list_matches: boolean | null
  config_line: string
}

export interface ServerNetwork {
  allowlist: { set: boolean; entries: AllowEntry[]; config_key: string }
  app_server: { ip: string | null; source: 'config' | 'detected' | null; config_line: string }
  workers: NetworkWorker[]
}

export const workspacesApi = {
  serverNetwork: (id: number): Promise<ServerNetwork> =>
    api.get(serverNetworkPath(id)).then(r => r.data as ServerNetwork),
  // Every workspace the caller touches — active, invited AND requested. The pending
  // rows are for display only; filter on status === 'active' before treating one as
  // somewhere the user can actually work.
  listWorkspaces: (): Promise<Workspace[]> =>
    api.get('/api/devtools/workspaces/').then(r => r.data as Workspace[]),
  // `discoverable` is silently refused on a public email domain (gmail et al) —
  // read it back off the response rather than assuming the request won.
  createWorkspace: (name: string, discoverable = false, slug?: string): Promise<Workspace> =>
    api.post('/api/devtools/workspaces/', {
      name,
      discoverable,
      ...(slug ? { slug } : {}),
    }).then(r => r.data as Workspace),
  // Which workspace is active is SERVER state, not a client preference, so web and
  // desktop can never disagree about where the next project lands.
  // The workspace's AI keys (Settings › AI providers): names only, a saved key never comes back.
  // Every project without keys of its own spends these.
  getWorkspaceKeys: (id: number): Promise<WorkspaceKeys> =>
    api.get(`/api/devtools/workspaces/${id}/ai-keys/`).then(r => r.data as WorkspaceKeys),
  saveWorkspaceKey: (id: number, provider: string, key: string): Promise<WorkspaceKeys> =>
    api.put(`/api/devtools/workspaces/${id}/ai-keys/`, { provider, key }).then(r => r.data as WorkspaceKeys),
  // Several keys in ONE write that lands whole or not at all (the create wizard's, R616).
  saveWorkspaceKeys: (id: number, keys: Record<string, string>): Promise<WorkspaceKeys> =>
    api.put(`/api/devtools/workspaces/${id}/ai-keys/`, { keys }).then(r => r.data as WorkspaceKeys),
  removeWorkspaceKey: (id: number, provider: string): Promise<WorkspaceKeys> =>
    api.delete(`/api/devtools/workspaces/${id}/ai-keys/${provider}/`).then(r => r.data as WorkspaceKeys),
  // Check now: ask the vendor whether the workspace's own key still works.
  checkWorkspaceKey: (id: number, provider: string): Promise<CredentialCheck> =>
    api.post(`/api/devtools/workspaces/${id}/ai-keys/${provider}/check/`).then(r => r.data as CredentialCheck),
  // The person's own GitHub, kept on this computer (the desktop app; hosted refuses it).
  // `state` is an Integrations row's: 'unchecked' while GitHub has not said whether it works.
  getMyGithub: (id: number): Promise<MyGithub> =>
    api.get(`/api/devtools/workspaces/${id}/my-github/`).then(r => r.data),
  saveMyGithub: (id: number, token: string): Promise<MyGithub> =>
    api.put(`/api/devtools/workspaces/${id}/my-github/`, { token }).then(r => r.data),
  removeMyGithub: (id: number): Promise<MyGithub> =>
    api.delete(`/api/devtools/workspaces/${id}/my-github/`).then(r => r.data),
  // The workspace's default harness (Settings › Harness): what every project with none of its
  // own runs, and work with no project. Any member; '' clears it.
  // ── Workspace settings › Naming: set once, every project inherits it ─────────
  // Every field in one PUT; '' clears one back to the built-in default. A refused field comes
  // back 422 as {detail, field}, rendered verbatim under that input.
  getNaming: (id: number): Promise<NamingTemplates> =>
    api.get(`/api/devtools/workspaces/${id}/naming/`).then(r => r.data as NamingTemplates),
  saveNaming: (id: number, naming: NamingTemplates): Promise<NamingTemplates> =>
    api.put(`/api/devtools/workspaces/${id}/naming/`, naming).then(r => r.data as NamingTemplates),
  // The dry-run behind the live preview — the SAME renderer that mints the real branch. An
  // invalid template is not an error status here; `signal` aborts it on the next keystroke.
  previewNaming: (id: number, branchTemplate: string, prTitleTemplate: string, commitTemplate: string, signal?: AbortSignal): Promise<NamingPreview> =>
    api.post(`/api/devtools/workspaces/${id}/naming/preview/`,
      { branch_template: branchTemplate, pr_title_template: prTitleTemplate, commit_template: commitTemplate }, { signal })
      .then(r => r.data as NamingPreview),
  setDefaultHarness: (id: number, harnessId: string): Promise<Workspace> =>
    api.patch(`/api/devtools/workspaces/${id}/`, { harness_id: harnessId }).then(r => r.data as Workspace),
  // On the desktop app: MY harness for this workspace (just me, kept on this computer), and which
  // of mine and the team's default runs here (`api/my_harness.py`).
  getMyHarness: (id: number): Promise<MyHarness> =>
    api.get(`/api/devtools/workspaces/${id}/my-harness/`).then(r => r.data as MyHarness),
  setMyHarness: (id: number, harnessId: string): Promise<MyHarness & { harness_name: string }> =>
    api.put(`/api/devtools/workspaces/${id}/my-harness/`, { harness_id: harnessId }).then(r => r.data),
  clearMyHarness: (id: number): Promise<MyHarness> =>
    api.delete(`/api/devtools/workspaces/${id}/my-harness/`).then(r => r.data as MyHarness),
  // The workspace's ChatGPT sign-in, by device code: a link and a one-time code to approve.
  workspaceChatgptLogin: (id: number): Promise<ChatGptLogin> =>
    api.post(`/api/devtools/workspaces/${id}/chatgpt/login/`).then(r => r.data as ChatGptLogin),
  workspaceChatgptLoginState: (id: number, loginId: string): Promise<ChatGptLoginState> =>
    api.get(`/api/devtools/workspaces/${id}/chatgpt/login/${loginId}/`).then(r => r.data as ChatGptLoginState),
  workspaceChatgptSignOut: (id: number): Promise<void> =>
    api.delete(`/api/devtools/workspaces/${id}/chatgpt/`).then(() => undefined),
  activateWorkspace: (id: number): Promise<Workspace> =>
    api.post(`/api/devtools/workspaces/${id}/activate/`).then(r => r.data as Workspace),
  // Typed search, never a directory: returns [] below 3 characters and caps at 8
  // hits, and only workspaces that opted into discovery are visible at all.
  searchWorkspaces: (q: string): Promise<WorkspaceSearchResult[]> =>
    api.get('/api/devtools/workspaces/search/', { params: { q } }).then(r => r.data as WorkspaceSearchResult[]),
  // [] unless the caller's email is verified AND on a verified, non-public domain.
  // An empty list is the normal case — never surface it as an error.
  workspaceSuggestions: (): Promise<WorkspaceSearchResult[]> =>
    api.get('/api/devtools/workspaces/suggestions/').then(r => r.data as WorkspaceSearchResult[]),
  requestWorkspaceJoin: (id: number): Promise<Workspace> =>
    api.post(`/api/devtools/workspaces/${id}/request/`).then(r => r.data as Workspace),
  acceptWorkspaceInvite: (id: number): Promise<Workspace> =>
    api.post(`/api/devtools/workspaces/${id}/accept/`).then(r => r.data as Workspace),
  approveWorkspaceMember: (id: number, userId: number): Promise<Workspace> =>
    api.post(`/api/devtools/workspaces/${id}/members/${userId}/approve/`).then(r => r.data as Workspace),
  // Removes a member, declines an invite, or leaves the workspace yourself — same
  // endpoint, the userId decides which.
  removeWorkspaceMember: (id: number, userId: number): Promise<void> =>
    api.delete(`/api/devtools/workspaces/${id}/members/${userId}/`).then(() => undefined),
  // Members, requests and invitations in one read. Any ACTIVE member may call it —
  // `is_admin` on the response, not the ability to load it, is what gates controls.
  // 403 for non-members.
  workspaceRoster: (id: number): Promise<WorkspaceRoster> =>
    api.get(`/api/devtools/workspaces/${id}/members/`).then(r => r.data as WorkspaceRoster),
  // Admin only. The slug is deliberately not patchable — it is already in every
  // invitation URL that has been sent. `discoverable` is refused (400) on a public
  // email domain, so read it back off the response rather than assuming it won.
  patchWorkspace: (id: number, data: { name?: string; discoverable?: boolean }): Promise<Workspace> =>
    api.patch(`/api/devtools/workspaces/${id}/`, data).then(r => r.data as Workspace),
  // Admin only, partial success by design: one bad address in a paste of six must
  // not lose the other five. `invited` is what was created; `skipped` says why each
  // other address was not sent.
  // A backend older than this UI answers with the bare created list: read it as all-sent.
  createInvitations: (id: number, emails: string[]): Promise<InviteBatch> =>
    api.post(`/api/devtools/workspaces/${id}/invitations/`, { emails })
      .then(r => (Array.isArray(r.data) ? { invited: r.data, skipped: [] } : r.data) as InviteBatch),
  revokeInvitation: (id: number, inviteId: number): Promise<void> =>
    api.delete(`/api/devtools/workspaces/${id}/invitations/${inviteId}/`).then(() => undefined),
  // The invitee's own click on an emailed link — not acceptWorkspaceInvite above,
  // which redeems an in-app invite the user can already see. Bound to the address
  // it was sent to: 403 (whose `detail` names that address) when signed in as
  // anyone else, 404 once expired, revoked or already used. Accepting also switches
  // the active workspace server-side, so re-read anything scoped to it.
  acceptInvitation: (token: string): Promise<Workspace> =>
    api.post(`/api/devtools/invitations/${encodeURIComponent(token)}/accept/`).then(r => r.data as Workspace),
  // Public: the invite link's own page reads it signed out. 404 once it is no use.
  getInvitation: (token: string): Promise<InvitePreview> =>
    api.get(`/api/devtools/invitations/${encodeURIComponent(token)}/`, { skipAuthRedirect: true })
      .then(r => r.data as InvitePreview),
  // Public: creates the account (or checks the existing one's password), joins, signs in.
  // A wrong password is a 401 that must stay on the page, not bounce to /login.
  joinInvitation: (token: string, password: string): Promise<Workspace> =>
    seedCsrf()
      .then(() => api.post(`/api/devtools/invitations/${encodeURIComponent(token)}/join/`, { password }, { skipAuthRedirect: true }))
      .then(r => r.data as Workspace),
  // Reversible, unlike removeWorkspaceMember — that difference is the whole point of
  // having both. Admin only; 409 on the last owner. The returned row describes the
  // SUSPENDED member, not the caller's own standing, so refetch the roster instead
  // of merging it into workspace state.
  suspendMember: (id: number, userId: number): Promise<Workspace> =>
    api.post(`/api/devtools/workspaces/${id}/members/${userId}/suspend/`).then(r => r.data as Workspace),
  // 404 when the member isn't currently suspended — a stale roster, not an error
  // worth alarming about; refetch and re-render.
  restoreMember: (id: number, userId: number): Promise<Workspace> =>
    api.post(`/api/devtools/workspaces/${id}/members/${userId}/restore/`).then(r => r.data as Workspace),
  // The desktop app's own backend: the active hosted workspace and whether its team key can be
  // spent from here (the team pass). Never the pass. 404 on hosted.
  thisComputer: (): Promise<ThisComputer> => api.get('/api/devtools/this-computer/').then(r => r.data as ThisComputer),
}

export interface ThisComputer {
  workspace: { id: number; name: string } | null
  team: {
    online: boolean; vendors: string[]; reason: string; expires_at: string | null
    // The team's GitHub chat may read here through its Varic server; null or absent for none.
    github?: { id: string; name: string; usable: boolean } | null
    // The team's databases chat may query here through its Varic server; absent from an older backend.
    databases?: { id: string; name: string; engine: string }[]
  }
}
