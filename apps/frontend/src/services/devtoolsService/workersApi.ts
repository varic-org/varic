import api from '../axios'

// One worker box. DEPLOYMENT-scoped, not per project: a box serves every project it is
// not explicitly excluded from, so there is no project id anywhere on this surface.
//
// `token` is deliberately absent. It rides the mint response once and is never read
// back — the list endpoint does not serve it, so a screenshot of this page is not a
// credential.
export interface WorkerHost {
  id: number
  name: string
  enabled: boolean
  work_kinds: string[]
  max_concurrent: number
  // null = this box has never checked in. The pane must SAY that; a blank cell is
  // indistinguishable from a box that connected and reported nothing.
  last_seen_at: string | null
  observed_at: string | null
  agent_version: string
  container_runtime: string
  runtime_version: string
  disk_free_gb: number
  workspace_root: string
  isolation: Record<string, unknown>
  last_error: string
}

export interface MintedWorker {
  id: number
  name: string
  token: string
}

export const workersApi = {
  // 403 for anyone who is not staff of this deployment — the fleet is not a
  // per-project resource and must never become an enumeration of other people's
  // machines. Read the status, not just the message: `fleetMessage` names that case.
  listWorkers: (): Promise<WorkerHost[]> =>
    api.get('/api/devtools/workers/').then(r => r.data as WorkerHost[]),
  // The ONLY response that carries the token. Show it once; there is no way to fetch
  // it again, by design.
  mintWorker: (name: string, workKinds: string[] = ['setup']): Promise<MintedWorker> =>
    api.post('/api/devtools/workers/', { name, work_kinds: workKinds }).then(r => r.data as MintedWorker),
}
