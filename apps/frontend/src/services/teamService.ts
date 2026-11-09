// The team's AI keys, model server and default harness, from the desktop app's own page: read and changed on the
// Varic server through the shell (apps/desktop/lib/cloudread.js, cloudkeys.js), which holds the
// sign-in. A key typed here goes to the shell and on to the server; nothing keeps it. Offline the
// shell answers the team's last read, with when (`at`).
import type { WorkspaceKeys } from './devtoolsService/projectTypes'
import type { CheckRun, EndpointIn, EndpointStatus } from './endpointTypes'
import { harnessSetNote } from '../utils/harnessNote'

/** `data` null with no `error`: not answered yet (signed out: the shell's sign-in is up). `at`:
 *  offline, when the server last gave `data`. `workspace`: the hosted workspace the rows are
 *  of -- what a change made from them names. */
export interface TeamRead<T> { data: T | null; error: string; at: string; workspace: number | null }

const bridge = () => (typeof window === 'undefined' ? undefined : window.varic)

/** The page can read and change the team's rows here (the desktop app's own page). */
export const hasTeamBridge = (): boolean => !!bridge()?.cloudRead && !!bridge()?.cloudProjectWrite

/** An error `extractError` reads, as it reads an axios refusal. */
const refusal = (detail: string) => Object.assign(new Error(detail), { response: { data: { detail } } })

async function read<T>(kind: 'aiKeys' | 'endpoint' | 'endpointRun', id?: string, after?: number): Promise<TeamRead<T>> {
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
  if (!res.ok) throw refusal(res.error || 'Your Varic server did not make that change.')
  harnessSetNote(res.harness_set)
  return res.data as unknown as T
}

/** A read that must answer now (a run's rows): its error is a refusal. */
async function must<T>(kind: 'endpoint' | 'endpointRun', id?: string, after?: number): Promise<T> {
  const got = await read<T>(kind, id, after)
  if (got.error || !got.data) throw refusal(got.error || 'Your Varic server did not answer.')
  return got.data
}

export const teamService = {
  keys: () => read<WorkspaceKeys>('aiKeys'),
  saveKey: (ws: number | null, provider: string, key: string) => write(ws, { action: 'team-key-save', provider, key }).then(() => undefined),
  removeKey: (ws: number | null, provider: string) => write(ws, { action: 'team-key-remove', provider }).then(() => undefined),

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
  stop: (ws: number, runId: string) => write<Partial<CheckRun>>(ws, { action: 'team-server-stop', run_id: runId }),
}
