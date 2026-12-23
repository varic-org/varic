// Mirrors backend opsconsole/api.py response schemas. Keep in sync.

export type AttentionSeverity =
  | 'failed'
  | 'stale'
  | 'over_capacity'
  | 'waiting'
  | 'starting'
  | 'stood_down'

export interface AttentionItem {
  id: number
  project_id: number
  project_name: string
  client: string
  host: string
  slug: string
  status_label: string
  last_error: string
  reason: string
  severity: AttentionSeverity
  heartbeat_age_seconds: number | null
  can_retry: boolean
}

// ── Boxes (/ops/boxes, /ops/host-work) ─────────────────────────────────────
// A box carries no token field of any kind, by construction on the backend.

export type BoxStatus = 'online' | 'offline' | 'never_seen' | 'disabled'

export interface Box {
  id: number
  name: string
  workspace_id: number | null
  workspace_name: string
  /** 'fleet' | 'box' | 'held' */
  runs_on: string
  status: BoxStatus
  status_label: string
  enabled: boolean
  os: string
  last_seen_at: string | null
  observed_at: string | null
  agent_version: string
  /** core.release.skew against the server: 'unknown' until the box has reported. */
  version_state: 'match' | 'differs' | 'incompatible' | 'unknown'
  runner_version: string
  isolation_ok: boolean
  disk_free_gb: number
  max_concurrent: number
  running: number
  queued: number
  project_count: number
  last_error: string
}

export interface BoxAttentionItem {
  key: string
  subject: string
  workspace_name: string
  status_label: string
  reason: string
  severity: 'failed' | 'stale' | 'waiting'
}

export interface BoxFleet {
  boxes: Box[]
  needs_attention: BoxAttentionItem[]
  generated_at: string
  server_version: string
  /** Boxes whose reported release is not the server's: behind, ahead, or naming none. */
  versions_differ: number
}

export type HostWorkState = 'queued' | 'running' | 'done' | 'failed'

export interface HostWorkRow {
  id: number
  kind: string
  state: HostWorkState
  /** null: work with no project (an agent's). */
  project_id: number | null
  project_name: string
  workspace_name: string
  box: string
  attempt: number
  phase: string
  error_kind: string
  reason: string
  cancel_requested: boolean
  created_at: string
  claimed_at: string | null
  ended_at: string | null
  lease_expires_at: string | null
  waiting_seconds: number | null
}
