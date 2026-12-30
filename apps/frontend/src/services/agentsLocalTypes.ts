import type { AgentTrigger, TriggerKind } from './agentsTriggerTypes'

export type TurnStatus = 'queued' | 'running' | 'done' | 'failed' | 'cancelled'

export interface AgentSources { ids: string[] | null; change: string[] }
/** A connected source an agent there may tick (`GET /api/agents/sources/`); `problem` is why it
 *  can't be asked now, in the resolver's words ('' when it can). */
export interface SourceRow {
  id: string; name: string; host: string; problem: string; database: boolean; mark?: string
  /** Only chosen people may use it. Absent from an older server. */
  limited?: boolean
  /** This person may not use it: shown by name and logo only, and they can't tick it. */
  no_access?: boolean
}

export interface AgentInput {
  name: string
  instructions: string
  model: string
  provider: string
  /** The project it works on; null works in a scratch folder of its own on its box. */
  project_id: number | null
  /** Its workspace (on create: else the active one). */
  workspace_id?: number | null
  /** "Runs on": the box an agent with no project runs on; null = the workspace's default. */
  box_id?: number | null
  tools: string[]
  workdir: string
  effort: string
  /** The GitHub repos it works on, owner/name; empty = its project's, if any. */
  repos?: string[]
  /** The connected sources it may ask: `ids` null = every one, those connected later too;
   *  `change` = the ones on Read and write (connection ids). */
  sources: AgentSources
  /** The Slack and Teams channels it posts in without asking; anywhere else asks. */
  posts_to?: PostChannel[]
  /** May its sandbox reach the internet. On when an agent is created. */
  network?: boolean
  /** Run in the sandbox (on) or on this computer with its tools (off). Local agents only. */
  sandbox?: boolean
  /** Each chat works in its own git worktree and branch. Local agents only. */
  worktree?: boolean
  /** Its own rules, ahead of the built-in ones (allow / ask / block). */
  rules?: AgentRule[]
  /** Five-field cron for looking for work on its own; '' = off. */
  proactive?: string
  /** The zone that cron runs in; '' = UTC. */
  proactive_tz?: string
  /** When a rule would ask: the person, the decision model ('auto'), or nobody ('all'). */
  approvals?: Approvals
}

export interface PostChannel { app: 'slack' | 'teams'; id: string; name: string }

export type Approvals = 'ask' | 'auto' | 'all'

/** Where an agent runs, as the providers and models routes take it: its project, else its
 *  workspace (null = the active one) on its "Runs on" box (null = the workspace's default). */
export type AgentScope = { project_id: number } | { workspace_id: number | null; box_id: number | null }

export interface AgentRule { pattern: string; action: 'allow' | 'ask' | 'block' }

/** A skill in an agent's memory folder: skills/<folder>/SKILL.md (or archive/ when archived). */
/** `used`: how many runs called or read it; `size`: bytes of every file in its folder. */
export interface MemorySkill { name: string; folder: string; description: string; archived: boolean; pinned: boolean; path: string; text: string; used: number; size: number }
export interface AgentMemory {
  notes: string
  people: string
  limits: Record<'MEMORY.md' | 'PEOPLE.md', number>
  skills: MemorySkill[]
  tidied_at: string | null
  pending: PendingMemoryChange[]
}
/** A change a memory review made that waits for a person; new_text is the file as it would be. */
export interface PendingMemoryChange { id: number; at: string; what: string; new_text: string }

export interface LocalAgent extends AgentInput {
  network: boolean
  sandbox: boolean
  rules: AgentRule[]
  proactive: string
  proactive_tz: string
  id: number
  session: number
  created_at: string
  updated_at: string
  last_turn: AgentTurn | null
  /** Chats running a turn right now. */
  working: number
  /** Those of them paused until a person answers an approval. */
  waiting?: number
  template: string
  template_version: number | null
  /** Whose access a run nobody asks for uses: its builder's name while they are an active member,
   *  else '' (only sources open to everyone). */
  built_by?: string
}

/** `chat`: Slack or Teams, either one; `slack`/`teams`: a trigger names a channel of that app. */
export type TemplateNeed = 'provider' | 'chat' | 'slack' | 'teams' | 'github' | 'source' | 'tracker'
/** Why a template's agent has no AI to run on: none here, several and none chosen, or a server
 *  none of whose models has passed Test server. */
export type ProviderGap = '' | 'none' | 'choose' | 'untested'
export type TemplateCategory = 'slack' | 'teams' | 'schedule' | 'github'
export interface TemplateInput { key: string; label: string; kind: 'slack_channel' | 'teams_channel' | 'time' | 'text'; default: string }

export interface AgentTemplate {
  key: string
  version: number
  title: string
  blurb: string
  category: TemplateCategory
  needs: TemplateNeed[]
  missing: TemplateNeed[]
  provider_gap: ProviderGap
  inputs: TemplateInput[]
  triggers: { kind: TriggerKind }[]
  try_prompt: string
  setup: string
}

export type TemplateInputValue = string | { id: string; name: string }
export interface TemplateCreateBody {
  project_id?: number
  workspace_id?: number | null
  key: string
  inputs: Record<string, TemplateInputValue>
  name?: string
  tz?: string
  /** Picked when several AIs are connected and none is chosen. */
  provider?: string
  model?: string
  effort?: string
  /** A GitHub template's repos, owner/name. */
  repos?: string[]
}

/** What an agent's GitHub reaches: the team's in the cloud, the person's own on this computer. */
export interface AgentGithubRepos { connected: boolean; repos: GithubRepo[] }
/** `clones` false: the agent has GitHub's API for it, but no copy to run its code in. */
export interface GithubRepo { full_name: string; private: boolean; clones?: boolean }
export interface TemplateCreated { agent: LocalAgent; triggers: AgentTrigger[] }

/** What filled the model's context at a turn's last call, in tokens (`agents_core.turn.parts`). */
export interface ContextParts { instructions: number; memory: number; message: number; turn: number; rest: number; resumed: boolean }

/** `cut`: its diff is too large to send, so its patch is empty. */
export interface CheckpointFile { path: string; binary: boolean; additions: number; deletions: number; cut?: boolean }

/** What a turn changed in a chat-built workstream's files. Empty when it changed nothing. */
export interface TurnCheckpoint {
  before?: string
  after?: string
  files?: CheckpointFile[]
  additions?: number
  deletions?: number
  /** The turn this one undid. */
  reverts?: number
  /** The turn that undid this one. */
  reverted_by?: number
}

export interface AgentTurn {
  id: number
  agent_id: number
  session: number
  /** `revert`: it undid another turn's changes, with no model call. */
  source: 'ui' | 'cli' | 'trigger' | 'revert'
  prompt: string
  status: TurnStatus
  /** Running, and paused until a person answers an approval. */
  waiting?: boolean
  final_text: string
  error: string
  trigger_id: number | null
  reply_to?: string | Record<string, unknown> | null
  origin: string
  /** The person who started a run from outside the app (a build from the Chrome extension). */
  by?: string
  /** Set when this run was a Chrome extension build that failed: "Build failed: why". */
  build_failed?: string
  /** `quiet`: it posts nothing in its Slack thread. */
  settings?: TurnSettings & { quiet?: boolean; approvals?: Approvals }
  /** The messages this run answers, when it answers several (they waited together); else `prompt`. */
  messages?: AgentMessage[]
  /** Tokens the turn used; `input` includes `cached`; `model` is the one that ran; `context` what the
   *  model held at its last call and `window` its limit, when the CLI said. Empty while running. */
  usage?: { input?: number; cached?: number; output?: number; cost?: number; model?: string; context?: number; window?: number
    parts?: ContextParts }
  /** Running, and a stop was asked for: the worker ends it at its next check. */
  stopping?: boolean
  checkpoint?: TurnCheckpoint
  started_at: string | null
  ended_at: string | null
  /** The limited connections it used that this reader may not use; then its answer, steps
   *  and error are not sent. Empty: shown. */
  hidden_by?: string[]
}

/** A message to an agent (an event): one a run answers, or one that waits for its chat's run to end. */
export interface AgentMessage { id: number; text: string; source: string; created_at: string | null }

/** `turn_id` is null while the message waits behind its chat's run. */
export interface SentMessage { turn_id: number | null; event_id: number; session: number; queued: boolean }

/** A deleted agent's worktree with work in it, left in the repo. `path` is null when only its branch is left. */
export interface KeptWork { path: string | null; branch: string }

/** `provider`: the one the turn ran on, kept once it starts (the agent may move to another). */
export type TurnSettings = Pick<AgentInput, 'model' | 'effort' | 'tools' | 'worktree'> & { provider?: string }

export interface AgentStep {
  id: number
  turn_id: number
  seq: number
  kind: 'model_text' | 'thinking' | 'tool_call' | 'tool_result' | 'error' | 'status' | 'approval' | 'approval_result' | 'context'
  name: string
  payload: unknown
  created_at: string
}

export interface AgentSteps {
  steps: AgentStep[]
  turn_status: TurnStatus
  hidden_by?: string[]
}

/** `installed` null: unknown here — a cloud project's box has the harnesses, and checks them per turn. */
export interface AgentsHealth {
  harnesses: Record<AgentProvider['harness'], { installed: boolean | null; version: string | null; bin: string | null; message: string }>
  installed: boolean | null
  version: string | null
  bin: string | null
  message: string
  sandbox?: SandboxStatus
}

/** A cloud project's sandbox is its box's: `ready` and `image` are null (unknown). */
export interface SandboxStatus {
  runtime: string | null
  ready: boolean | null
  message: string
  image: boolean | null
  building: boolean
  error: string
  declined: boolean
  download_mb: number
  disk_mb: number
}

/** Model keys saved for every agent in a cloud project's workspace: names only. */
export interface WorkspaceKeys {
  workspace: string
  can_edit: boolean
  keys: { provider: string; label: string }[]
}

export interface AgentProvider {
  id: string
  label: string
  harness: 'claude' | 'codex' | 'pi'
  /** A Claude subscription or ChatGPT sign-in: acts on this computer only, never in the cloud. */
  sign_in?: boolean
  /** The scope's model's vendor: what an agent with no provider runs on. */
  default?: boolean
}

export interface AgentSession {
  session: number
  title: string
  /** True when someone renamed the chat; otherwise `title` is its first message. */
  renamed?: boolean
  turns: number
  source: AgentTurn['source']
  origin: string
  /** Who started it from outside the app ("You" for the reader), by no trigger of the agent's; else ''. */
  by?: string
  trigger_id: number | null
  /** The latest turn's: what the chat is doing now. */
  status: TurnStatus
  waiting?: boolean
  /** Set when the chat is a Chrome extension build that failed: "Build failed: why". */
  build_failed?: string
  steps: number
  answer: string
  error: string | null
  started_at: string
  last_at: string
  /** With a search: the first message or answer that matched. */
  match: string
  /** As on a turn: its answer and error are not sent. */
  hidden_by?: string[]
}

/** `cost_usd` is null when every run in the group is unpriced. */
export interface UsageBucket { runs: number; cost_usd: number | null; tokens: number }

export interface AgentUsageRun {
  turn_id: number | null
  session: number
  source: AgentTurn['source']
  status: 'done' | 'failed' | 'cancelled'
  model: string
  input_tokens: number
  cached_input_tokens: number
  output_tokens: number
  cost_usd: number | null
  priced_by: 'harness' | 'catalog' | 'vendor' | 'none'
  duration_ms: number | null
  ended_at: string
  chat_exists: boolean
  /** What it came to: its answer's first line, why it failed, or Stopped. */
  outcome: string
  /** You, a teammate's name, CLI, a Slack person, or its trigger. */
  started_by: string
}

export interface AgentUsageReport {
  days: number
  tz: string
  totals: {
    runs: number; failed: number; cost_usd: number; unpriced_runs: number
    input_tokens: number; cached_input_tokens: number; output_tokens: number
  }
  /** Null when there are no runs; cost is averaged over priced runs only. */
  per_run: { cost_usd: number | null; tokens: number | null; duration_ms: number | null }
  daily: { date: string; runs: number; failed: number; cost_usd: number; tokens: number }[]
  by_model: (UsageBucket & { model: string })[]
  by_source: (UsageBucket & { source: string })[]
  /** `email` is '' for non-admins; `via`/`vouched` describe an outside person (kind 'outside'). */
  by_person: (UsageBucket & { person: string; email: string; kind: 'member' | 'outside' | 'none' | 'unknown'; via: string; vouched: boolean })[]
  recent: AgentUsageRun[]
}

/** Whether the workspace can give an agent each issue tool now: a tracker that creates issues, a GitHub that reaches its repo. */
export interface AgentIssueTools {
  issues: boolean
  pull_requests: boolean
}

export interface AgentBrowserStatus {
  state: 'disabled' | 'installing' | 'ready' | 'failed'
  message: string
}
