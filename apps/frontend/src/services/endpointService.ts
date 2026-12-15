import api from './axios'
import { teamService } from './teamService'

export * from './endpointTypes'
import type {
  CheckInfo, CheckRun, EndpointCompat, EndpointIn, EndpointStatus,
} from './endpointTypes'

/** Whose server: a project's id (its own override), or a workspace's (what every project with
 *  none of its own, and work with no project, dials). `{ team }`: hosted workspace `team`'s, from
 *  the desktop app's own page, through the shell (`teamService`) -- the workspace the card drew. */
export type TeamScope = { team: number }
export type EndpointScope = number | { workspaceId: number } | TeamScope
export const isTeamScope = (s: EndpointScope | null): s is TeamScope => !!s && typeof s === 'object' && 'team' in s

// A team run lives on the Varic server: its id carries that and its workspace, so a poll or a
// Stop goes there too -- `team:<workspace>:<run>`.
const teamRun = (runId: string): { ws: number; id: string } | null => {
  const m = /^team:(\d+):(.+)$/.exec(runId)
  return m ? { ws: Number(m[1]), id: m[2] } : null
}

// `services/backend/devtools/api/endpoint.py` serves all four for every project and workspace.
const base = (scope: Exclude<EndpointScope, TeamScope>) => (typeof scope === 'number'
  ? `/api/devtools/projects/${scope}/endpoint/`
  : `/api/devtools/workspaces/${scope.workspaceId}/endpoint/`)

/** THE CLIENT MUST BE THE LAST TO GIVE UP, so no response the server successfully produced
 *  is discarded: the server's whole-conversation budget for probing the user's server is
 *  twenty minutes (`services/credentials_core/serverprobe.py`, TOTAL_BUDGET_S), and the shared
 *  axios default of 10s is under it. A DELETE that expired there aborted the request while
 *  Django committed the disconnect, so the pane kept drawing a connected server whose key
 *  was already gone — which is the one failure in this file that cannot be retried away. */
const PROBE_TIMEOUT_MS = 1_230_000

/** The status, floored field by field.
 *
 *  `as EndpointStatus` on a response body is a claim tsc believes and nothing checks: a
 *  server serving an older shape satisfies the cast and hands the view `undefined` where it
 *  reads an array. `view.embeddingModels.includes(...)` then throws in RENDER, and this app
 *  has no error boundary anywhere — so one stale field blanks the whole SPA rather than one
 *  tab. The cloud ships this SPA in an nginx image and Django separately, with nothing
 *  ordering the two. */
export const statusOf = (res: Partial<EndpointStatus>): EndpointStatus => ({
  connected: res.connected ?? false,
  host: res.host ?? '',
  models: res.models ?? [],
  embedding_models: res.embedding_models ?? [],
  tool_support: res.tool_support ?? '',
  compat: compatOf(res.compat),
  token_set: res.token_set ?? false,
  checks: res.checks && typeof res.checks === 'object' ? res.checks : {},
})

/** The record's floor: a plane serving the older shape measured nothing, and "nothing
 *  measured" is a record with no models in it — not `undefined` reaching a `.models` read. */
const compatOf = (res: Partial<EndpointCompat> | undefined): EndpointCompat => ({
  ...(res?.measured_at ? { measured_at: res.measured_at } : {}),
  models: res?.models && typeof res.models === 'object' ? res.models : {},
})

/** A run page, floored field by field for `statusOf`'s reason: a backend serving an older
 *  shape must not hand the panel `undefined` where it reads an array. */
export const runOf = (res: Partial<CheckRun>): CheckRun => ({
  run_id: res.run_id ?? '',
  state: res.state ?? 'failed',
  seq: res.seq ?? 0,
  tested_model: res.tested_model ?? '',
  requested_model: res.requested_model ?? '',
  rows: Array.isArray(res.rows) ? res.rows : [],
  error: res.error ?? '',
  verdict: res.verdict ?? '',
  blocking: res.blocking ?? [],
  unfinished: res.unfinished ?? [],
  unconfirmed: res.unconfirmed ?? [],
  warnings: res.warnings ?? [],
  models: res.models ?? [],
  embedding_models: res.embedding_models ?? [],
  needs_model: res.needs_model ?? false,
  requests: res.requests ?? 0,
  min_window: res.min_window ?? 0,
  wire: res.wire ?? '',
  queued_s: res.queued_s ?? 0,
  note: res.note ?? '',
  http_note: res.http_note ?? '',
})

const CHECKS = '/api/devtools/endpoint/checks/'

const teamRunOf = (ws: number) => (res: Partial<CheckRun>): CheckRun => {
  const run = runOf(res)
  return { ...run, run_id: run.run_id && `team:${ws}:${run.run_id}` }
}

export const endpointService = {
  /** Whether this project has a server, which one, and what it serves. Never the key. */
  get: (scope: EndpointScope): Promise<EndpointStatus> => (isTeamScope(scope) ? teamService.serverNow().then(statusOf)
    : api.get(base(scope), { timeout: PROBE_TIMEOUT_MS }).then(r => statusOf(r.data ?? {}))),

  /** Store it. A refusal rejects with the server's own reason. */
  save: (scope: EndpointScope, payload: EndpointIn): Promise<EndpointStatus> => (isTeamScope(scope)
    ? teamService.saveServer(scope.team, { ...payload,
      check_run_id: payload.check_run_id && (teamRun(payload.check_run_id)?.id ?? payload.check_run_id) }).then(statusOf)
    : api.put(base(scope), payload, { timeout: PROBE_TIMEOUT_MS }).then(r => statusOf(r.data ?? {}))),

  /** Take it off — address, key and discovered models together. */
  disconnect: (scope: EndpointScope): Promise<EndpointStatus> => (isTeamScope(scope) ? teamService.removeServer(scope.team).then(statusOf)
    : api.delete(base(scope), { timeout: PROBE_TIMEOUT_MS }).then(r => statusOf(r.data ?? {}))),

  /** Start a Test server run — for a project's or a workspace's server, or for the create
   *  wizard (`scope` null). Returns at once with the run's id; the checks run in the background. */
  startChecks: (scope: EndpointScope | null, payload: EndpointIn, stored = false): Promise<string> => (isTeamScope(scope)
    ? teamService.startChecks(scope.team, payload, stored).then(id => (id ? `team:${scope.team}:${id}` : ''))
    : api.post(scope === null ? CHECKS : `${base(scope)}checks/`, { ...payload, stored })
      .then(r => String(r.data?.run_id ?? ''))),

  /** The rows that arrived after `after`, and the roll-up once the run has ended. */
  checks: (runId: string, after: number): Promise<CheckRun> => {
    const team = teamRun(runId)
    return team !== null ? teamService.run(team.id, after).then(teamRunOf(team.ws))
      : api.get(`/api/devtools/endpoint/checks/${runId}/`, { params: { after } }).then(r => runOf(r.data ?? {}))
  },

  cancelChecks: (runId: string): Promise<CheckRun> => {
    const team = teamRun(runId)
    return team !== null ? teamService.stop(team.ws, team.id).then(teamRunOf(team.ws))
      : api.post(`/api/devtools/endpoint/checks/${runId}/cancel/`).then(r => runOf(r.data ?? {}))
  },

  checksCatalog: (): Promise<CheckInfo[]> =>
    api.get('/api/devtools/endpoint/checks/catalog/').then(r => r.data?.checks ?? []),
}
