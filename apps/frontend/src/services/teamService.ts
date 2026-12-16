// The team's AI keys, model server, harnesses, default harness and naming (Branches & PRs), from the desktop app's own page: read and changed on the
// Varic server through the shell (apps/desktop/lib/cloudread.js, cloudkeys.js), which holds the
// sign-in. A key typed here goes to the shell and on to the server; nothing keeps it. Offline the
// shell answers the team's last read, with when (`at`).
import type { Harness, HarnessInput } from './devtoolsService/harnessTypes'
import type { CredentialCheck } from './devtoolsService/credentialTypes'
import type { NamingPreview, NamingTemplates, WorkspaceKeys } from './devtoolsService/projectTypes'
import type { CheckRun, EndpointIn, EndpointStatus } from './endpointTypes'
import { harnessSetNote } from '../utils/harnessNote'

/** `data` null with no `error`: not answered yet (signed out: the shell's sign-in is up). `at`:
 *  offline, when the server last gave `data`. `workspace`: the hosted workspace the rows are
 *  of -- what a change made from them names. */
export interface TeamRead<T> { data: T | null; error: string; at: string; workspace: number | null }

const bridge = () => (typeof window === 'undefined' ? undefined : window.varic)

/** The page can read and change the team's rows here (the desktop app's own page). */
export const hasTeamBridge = (): boolean => !!bridge()?.cloudRead && !!bridge()?.cloudProjectWrite

/** An error `extractError` reads, as it reads an axios refusal; `field`: the input it is about. */
const refusal = (detail: string, field?: string) => Object.assign(new Error(detail), { response: { data: { detail, field } } })

async function read<T>(kind: 'aiKeys' | 'endpoint' | 'endpointRun' | 'teamHarnesses', id?: string, after?: number): Promise<TeamRead<T>> {
  const a = await bridge()!.cloudRead!(kind, id, after)
  return { data: (a.data as T | undefined) ?? null, error: a.error ?? '', at: a.at ?? '', workspace: a.workspace?.id ?? null }
}

type TeamChange = DistributiveOmit<Extract<import('../utils/cloudProjects').CloudChange, { workspace_id: number }>, 'workspace_id'>
type DistributiveOmit<T, K extends PropertyKey> = T extends unknown ? Omit<T, K> : never

/** A change to the team's rows of hosted workspace `ws` -- the one the card drew. The shell
 *  refuses it when that is no longer the active one, so it never lands in another workspace. */
async function write<T = unknown>(ws: number | null, change: TeamChange): Promise<T> {
  if (!ws) throw refusal('The team’s AI providers have not been read yet. Try again in a moment.')
  const res = await bridge()?.cloudProjectWrite?.({ ...change, workspace_id: ws } as import('../utils/cloudProjects').CloudChange)
  if (!res) throw refusal('This needs the Varic desktop app.')
  if (!res.ok) throw refusal(res.error || 'Your Varic server did not make that change.', res.field)
  harnessSetNote(res.harness_set)
  return res.data as unknown as T
}

/** A read that must answer now (a run's rows): its error is a refusal. */
async function must<T>(kind: 'endpoint' | 'endpointRun', id?: string, after?: number): Promise<T> {
  const got = await read<T>(kind, id, after)
  if (got.error || !got.data) throw refusal(got.error || 'Your Varic server did not answer.')
  return got.data
}

/** The hosted workspace's naming: `workspace` the one read, `role` the person's there. */
export interface TeamNaming { data: NamingTemplates | null; error: string; signedIn: boolean; workspace: number | null; role: string }

/** Naming as the shell takes it: every field, nothing else (not the read-only trackers). */
const namingFields = (n: NamingTemplates) => ({
  branch_template: n.branch_template, pr_title_template: n.pr_title_template, commit_template: n.commit_template,
  require_issue_key: n.require_issue_key, issue_key_pattern: n.issue_key_pattern, issue_key_required_in: [...n.issue_key_required_in],
  issue_tracker: n.issue_tracker, issue_tracker_scope: n.issue_tracker_scope, agents_create_issues: n.agents_create_issues,
})

/** A harness as the shell takes one: every field, nothing else. */
const roles = (h: HarnessInput) => ({
  name: h.name, description: h.description, worker_model: h.worker_model, review_model: h.review_model,
  worker_effort: h.worker_effort ?? '', review_effort: h.review_effort ?? '', premap_enabled: h.premap_enabled,
  arch_review_enabled: h.arch_review_enabled, agent_models: { ...h.agent_models } as Record<string, string>,
})

export const teamService = {
  keys: () => read<WorkspaceKeys>('aiKeys'),
  saveKey: (ws: number | null, provider: string, key: string) => write(ws, { action: 'team-key-save', provider, key }).then(() => undefined),
  removeKey: (ws: number | null, provider: string) => write(ws, { action: 'team-key-remove', provider }).then(() => undefined),
  /** Ask the vendor whether the team's stored key works. */
  checkKey: (ws: number | null, provider: string) => write<CredentialCheck>(ws, { action: 'team-key-check', provider }),

  server: () => read<Partial<EndpointStatus>>('endpoint'),
  serverNow: () => must<Partial<EndpointStatus>>('endpoint'),
  saveServer: (ws: number, p: EndpointIn) => write<Partial<EndpointStatus>>(ws, { action: 'team-server-save', base_url: p.base_url,
    token: p.token, model: p.model ?? '', check_run_id: p.check_run_id ?? '' }),
  removeServer: (ws: number) => write<Partial<EndpointStatus>>(ws, { action: 'team-server-remove' }),
  startChecks: (ws: number, p: EndpointIn, stored: boolean) => write<{ run_id: string }>(ws, { action: 'team-server-test',
    base_url: p.base_url, token: p.token, model: p.model ?? '', stored }).then(d => d.run_id),
  run: (runId: string, after: number) => must<Partial<CheckRun>>('endpointRun', runId, after),
  saveHarness: (ws: number | null, harnessId: string) => write(ws, { action: 'team-harness-save', harness_id: harnessId }).then(() => ({})),
  clearHarness: (ws: number | null) => write(ws, { action: 'team-harness-clear' }).then(() => undefined),
  /** The workspace's TEAM harnesses, as the Varic server holds them (it is their only home). */
  harnesses: async (): Promise<Harness[]> => {
    const got = await read<{ harnesses: Harness[] }>('teamHarnesses')
    if (got.error || !got.data) throw refusal(got.error || 'Your Varic server did not answer.')
    return got.data.harnesses
  },
  createHarness: (ws: number | null, h: HarnessInput) => write<Harness>(ws, { action: 'team-harness-create', ...roles(h) }),
  updateHarness: (ws: number | null, id: string, h: HarnessInput) => write<Harness>(ws, { action: 'team-harness-update', harness_id: id, ...roles(h) }),
  deleteHarness: (ws: number | null, id: string) => write(ws, { action: 'team-harness-delete', harness_id: id }).then(() => undefined),
  naming: async (): Promise<TeamNaming> => {
    const a = await bridge()!.cloudRead!('naming')
    return { data: (a.data as NamingTemplates | undefined) ?? null, error: a.error ?? '', signedIn: a.signedIn,
      workspace: a.workspace?.id ?? null, role: a.workspace?.role ?? '' }
  },
  saveNaming: (ws: number, n: NamingTemplates) => write<NamingTemplates>(ws, { action: 'team-naming-save', ...namingFields(n) }),
  previewNaming: (ws: number, branch: string, prTitle: string, commit: string) => write<NamingPreview>(ws,
    { action: 'team-naming-preview', branch_template: branch, pr_title_template: prTitle, commit_template: commit }),
  stop: (ws: number, runId: string) => write<Partial<CheckRun>>(ws, { action: 'team-server-stop', run_id: runId }),
}
