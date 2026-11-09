// The workflow wire shapes — the definitions, runs and gate payloads the workflow API
// answers with. Split out of workflowService.ts so the calls and the shapes they carry
// sit in siblings, the way every module in devtoolsService/ already does.
// They are API types, so they stay HERE beside their service and not in src/types/:
// src/types/ is for domain vocabulary shared between features, not for the wire.
// --- types (mirror backend/agentbuilder/schemas.py + api_workflow.py) --------

export interface WorkflowNode {
  id: string
  type: string
  integration?: string | null
  capability?: string | null
  config: Record<string, unknown>
  position?: { x: number; y: number } | null
}

export interface WorkflowEdge {
  source: string
  target: string
  branch?: string | null
}

// Compact last-run summary attached to each definition in the list (R10).
export interface WorkflowLastRun {
  id: number
  status: 'running' | 'awaiting_approval' | 'done' | 'handled' | 'failed' | 'rejected' | 'cancelled'
  finished_at: string | null
  summary: string
  reason?: string
  ok_count?: number
  failed_count?: number
}

export interface WorkflowDef {
  id: number
  name: string
  version: number
  is_active: boolean
  nodes: WorkflowNode[]
  edges: WorkflowEdge[]
  last_run?: WorkflowLastRun | null
  recent_statuses?: string[]
  // 'user' (deletable) or 'default' (system-seeded, e.g. the Slack '@varic …'
  // handler — protected). `deletable` is the derived flag any delete affordance
  // must honor; `hidden` reserves a future show/hide toggle (false everywhere now).
  kind?: 'user' | 'default'
  deletable?: boolean
  hidden?: boolean
}

export interface WorkflowTemplate {
  key: string
  name: string
  description: string
  nodes: WorkflowNode[]
  edges: WorkflowEdge[]
}

/** What a step spent on its model, every pass summed (R334) — the runner's vocabulary.
    A count the API did not report and a price the seam does not know are null, never zero. */
export interface NodeMetrics {
  passes: number
  /** Times the model was asked — a tool loop is one pass, many turns. */
  turns: number
  /** Tool reads + source calls — what the panel prints as "N calls". */
  calls: number
  input_tokens: number | null
  cache_read: number | null
  cache_write: number | null
  output_tokens: number | null
  model: string
  cost_usd: number | null
  /** Desktop only: the run spent a subscription, so the dollar figure is derived, not billed. */
  notional?: boolean
}

export interface NodeRunRow {
  id: number
  node_id: string
  node_type: string
  status: 'pending' | 'running' | 'awaiting_approval' | 'done' | 'failed' | 'skipped'
  inputs: Record<string, unknown>
  outputs: Record<string, unknown>
  error: string
  latency_ms: number | null
  /** Null when the step made no model call. Optional because the local plane does not
      serve it yet (PR-2) — absent and null must read differently: absent says nothing. */
  metrics?: NodeMetrics | null
  /** Served ONLY on the row named by `?trace=<node_id>` (PR-6) and absent everywhere else —
      the 5 s run poll never pays for traces. A live step's trace grows between polls. */
  trace?: TraceEvent[]
}

/** One thing a step did, as its context emitted it. `t` is seconds since the step started;
    a run recorded before PR-6 has events with no `t`. Every other field is the kind's own. */
export interface TraceEvent {
  kind: string
  t?: number
  [field: string]: unknown
}

export interface WorkflowRunRow {
  id: number
  status: 'running' | 'awaiting_approval' | 'done' | 'handled' | 'failed' | 'rejected' | 'cancelled'
  /** Which workflow this run belongs to. Null for an ad-hoc run or a deleted definition;
      optional so a backend that predates the field still typechecks — a `?run=` deep link
      then resolves to nothing and the Workflows list stays on screen, which is the same
      thing it does for a run that cannot be found. */
  definition_id?: number | null
  trigger_payload: Record<string, unknown>
  error: string
  reason?: string
  ok_count?: number
  failed_count?: number
  node_run_count: number
  started_at?: string | null
  completed_at?: string | null
  /** The sum of the steps' model spend; null the moment any model-calling step cannot be
      priced. A launched ticket's cost is NOT in it — linked beside, never added. Optional
      for the same reason as `metrics`. */
  cost_usd?: number | null
  /** One entry per launch_run step that named a ticket; `coding_cost_usd` is their sum,
      null when there are none or any one is still unpriced. Optional for the same reason. */
  coding?: CodingTicket[]
  coding_cost_usd?: number | null
}

/** A coding ticket the run launched, with the ticket's OWN recorded spend — linked beside
    the run's model cost, never summed into it (decision 4). `key` is the human id the
    launch step prints (`WF-31-1`); `cost_usd` is null until the runner reports one. */
export interface CodingTicket {
  ticket_id: string
  key: string | null
  cost_usd: number | null
  pr_url: string
}

export interface WorkflowRunDetail extends WorkflowRunRow {
  node_runs: NodeRunRow[]
}

// fix gates (kind='fix_diff'): the real PR-head...staging compare the human approves
export interface FixDiffCompare {
  files: { filename: string; additions: number; deletions: number; patch?: string; patch_truncated?: boolean }[]
  commits: { sha: string; message: string }[]
  additions: number
  deletions: number
  truncated: boolean
}

export interface FixComment {
  id?: number
  user?: string
  path?: string | null
  line?: number | null
  body?: string
  html_url?: string
  label?: string   // per-item classify: 'critical' | 'major' | 'minor' (addressed comments)
  reason?: string  // per-item classify: short justification for the label
}

export interface GateProposal {
  integration: string
  capability: string
  params: Record<string, unknown>
  blast_radius: string
  summary: string
  // review gates (kind='review_finding') carry the finding so the panel renders cards
  kind?: string
  severity?: string
  path?: string | null
  line?: number | null
  body?: string
  // fix gates (kind='fix_diff') carry the target PR + the real compare
  target?: { repo?: string; pr_number?: number; head_branch?: string; pr_url?: string }
  staging_branch?: string
  compare?: FixDiffCompare
  comments?: FixComment[]
  comments_truncated?: boolean
  // reply gates (kind='reply_proposal') carry the invalid comment + the proposed reply
  comment?: FixComment
  reply?: string
}

export type ReviewVerdict = 'comment' | 'approve' | 'changes'

export interface Capability {
  integration: string
  integration_name: string
  id: string
  label: string
  tier?: string
  blast_radius?: string
}

/** What an agent step may be allowed to DO. Served by the backend, never declared here:
    a canvas carrying its own copy would offer a tool the engine does not have the moment
    the two drift, and the tool boundary is not a place to have two answers. */
export interface ToolRow {
  id: string
  /** read = observe · ask = call out and read back · change = write, run, post. */
  band: 'read' | 'ask' | 'change'
  label: string
  summary: string
}

export interface WorkflowRegistry {
  triggers: Capability[]
  sources: Capability[]
  queries: Capability[]
  actions: Capability[]
  /** Optional so an older backend that omits it still typechecks — the canvas then
      offers no tools at all, which is the safe direction to be wrong in. */
  tools?: ToolRow[]
  /** What a NEW agent node pre-fills its (required) model with, resolved server-side
      for THIS project by the same functions the engine uses at run time. Optional so
      an older backend that omits them still typechecks — the builder then falls back
      to the catalog's own default rather than presenting a blank required field. */
  agent_default_model?: string
  agent_review_model?: string
}

export interface WorkflowDefIn {
  project_id: number
  name: string
  nodes: WorkflowNode[]
  edges: WorkflowEdge[]
  is_active?: boolean
}
