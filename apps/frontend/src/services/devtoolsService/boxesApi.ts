import api from '../axios'

// A workspace's boxes, and the setup checklist that asks for one. Every sentence on a step
// is the server's (`devtools/readiness.py`); the client only chooses what to draw beside it.

/** 'box' is a cloud project's; 'repo' (the folder on this computer) is a local one's. */
export type StepKey = 'credentials' | 'box' | 'repo' | 'rulebook' | 'setup'
export type StepState = 'done' | 'todo' | 'running' | 'waiting' | 'queued' | 'blocked' | 'failed' | 'offline'
/** What the step can offer a press for. Null when nothing here would help. */
export type StepAction = 'start_setup' | 'queue_setup' | 'retry_rulebook' | 'scan_rulebook' | 'retry_setup'

export interface ReadinessStep {
  key: StepKey
  state: StepState
  title: string
  detail: string
  /** The paragraph under an open step. '' when there is none. */
  reason: string
  action: StepAction | null
}

export interface ReadinessBox {
  id: number
  name: string
  os: string
  online: boolean
  /** Enrolled moments ago, channel not up yet: the step says "connecting…", not offline. */
  connecting: boolean
  last_seen_at: string | null
}

export interface Readiness {
  complete: boolean
  done_count: number
  total: number
  /** How long to wait before asking again, in seconds. The server's call, not ours. */
  poll_s: number
  /** Null on a local project: it has no workspace and no box. */
  workspace_id: number | null
  box: ReadinessBox | null
  steps: ReadinessStep[]
}

/** One box, as a member sees it. Never a token. */
export interface BoxRow {
  id: number
  name: string
  os: string
  online: boolean
  last_seen_at: string | null
  is_default: boolean
  enrolled: boolean
  token_prefix: string
  /** "This computer" (the desktop app): no install command, never the default, never removed. */
  this_computer: boolean
  /** The release the box last reported, verbatim, and its server's. */
  agent_version: string
  server_version: string
  /** `differs`: another patch of the server's minor; `incompatible`: another minor or major;
   *  `unknown`: it has not reported, or named no version. "This computer" is always `match`. */
  version_state: VersionState
}

export type VersionState = 'match' | 'differs' | 'incompatible' | 'unknown'

/** The single-use command a member copies. It carries an INSTALL token, never the box's. */
export interface BoxInstall {
  box: BoxRow
  install_command: string
  expires_at: string
}

export const boxesApi = {
  /** `body` is null when the server said 304: keep what you have. A local project's is
   *  the orchestrator's (`local_readiness.py`), same shape. */
  getReadiness: (projectId: number, etag = ''): Promise<{ body: Readiness | null; etag: string }> =>
    api.get(`/api/devtools/projects/${projectId}/readiness/`, {
      headers: etag ? { 'If-None-Match': etag } : {},
      validateStatus: s => s === 200 || s === 304,
    }).then(r => ({
      body: r.status === 304 ? null : r.data as Readiness,
      etag: String(r.headers.etag ?? ''),
    })),
  listBoxes: (workspaceId: number): Promise<BoxRow[]> =>
    api.get(`/api/devtools/workspaces/${workspaceId}/boxes/`).then(r => r.data as BoxRow[]),
  /** Any member: a new box and the one command that connects a server to it. */
  addBox: (workspaceId: number): Promise<BoxInstall> =>
    api.post(`/api/devtools/workspaces/${workspaceId}/boxes/`).then(r => r.data as BoxInstall),
  /** Any member: the box's live install command, the same one on every mount and tab.
   *  `fresh` is "Get a new command": it replaces any unused earlier one. */
  installCommand: (workspaceId: number, boxId: number, fresh = false): Promise<BoxInstall> =>
    api.post(`/api/devtools/workspaces/${workspaceId}/boxes/${boxId}/install-command/`, null,
      fresh ? { params: { fresh: true } } : undefined)
      .then(r => r.data as BoxInstall),
  /** Any member: new projects in this workspace land on this box. */
  setDefaultBox: (workspaceId: number, boxId: number): Promise<BoxRow> =>
    api.put(`/api/devtools/workspaces/${workspaceId}/default-box/`, { box_id: boxId }).then(r => r.data as BoxRow),
  /** Any member: a dead box leaves the workspace; answers with the boxes that remain (the default
   *  moved off it). 409 names the projects still on it: move them first. */
  removeBox: (workspaceId: number, boxId: number): Promise<BoxRow[]> =>
    api.delete(`/api/devtools/workspaces/${workspaceId}/boxes/${boxId}/`).then(r => r.data as BoxRow[]),
  /** Any member: the command that takes a removed box's agent off its server. The server
   *  builds it, because only the server knows its public address. */
  uninstallCommand: (workspaceId: number): Promise<string> =>
    api.get(`/api/devtools/workspaces/${workspaceId}/boxes/uninstall-command/`)
      .then(r => (r.data as { uninstall_command: string }).uninstall_command),
  setProjectBox: (projectId: number, boxId: number): Promise<BoxRow> =>
    api.patch(`/api/devtools/projects/${projectId}/box/`, { box_id: boxId }).then(r => r.data as BoxRow),
  cancelQueuedSetup: (projectId: number): Promise<{ cancelled: boolean }> =>
    api.delete(`/api/devtools/projects/${projectId}/setup/queued/`).then(r => r.data),
}
