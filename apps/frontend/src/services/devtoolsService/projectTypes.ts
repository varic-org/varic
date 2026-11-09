export interface ProjectUpdate {
  name?: string
  github_repo?: string
  intelligence_level?: string
  // Harness id ('fast'/'balanced'/'quality' or a custom hex id); '' clears back
  // to the tier fallback.
  harness_id?: string
}

// User-configurable harness: which models run each agent on a ticket run.
// Replaces the fixed intelligence-level tiers in Settings.
export type HarnessAgentKey = 'sherlock' | 'bughunter' | 'architect' | 'auditor'

export interface HarnessModel {
  id: string
  name: string
  // Added 2026-08-05 for the model picker. Optional so an older backend that
  // returns only {id, name} still typechecks and still renders.
  provider?: string
  /** 'claude' | 'codex' | 'pi' | 'endpoint' — which CLI runs it. Caption only. */
  runtime?: string
  capabilities?: string[]
  /** The model's own effort ladder, weakest → strongest (codex:
      low/medium/high/xhigh). Empty/absent = no runtime effort knob → the
      picker draws no thinking row (FB-19). */
  reasoning_levels?: string[]
  /** Tokens (picker detail meta line, "200k context"). 0/absent = unknown. */
  context_window?: number
  /** The level the model runs on when nothing is armed — the picker's
      "({Provider} default)" Reasoning-card marker. ''/absent = no marker. */
  default_reasoning_level?: string
  /** Legacy short names ('opus', 'haiku') older workflow nodes were saved with.
      Lets the builder label a stored alias without a hand-copied map. */
  aliases?: string[]
  /** 'cheap' | 'mid' | 'best' | 'frontier'. Lets the UI say what a vendor's crew
      is made of by reading the catalog, instead of a second copy of the tier
      table here that rots the moment a model is added. */
  tier?: string
}

export interface Harness {
  // Builtin slug ('fast'/'balanced'/'quality') or a custom hex id — NOT numeric.
  id: string
  name: string
  description: string
  is_builtin: boolean
  worker_model: string
  review_model: string
  /** Per-slot reasoning effort (FB-19). null/absent = unset — the model runs on
      its own default. Only ever a value from that model's reasoning_levels. */
  worker_effort?: string | null
  review_effort?: string | null
  premap_enabled: boolean
  arch_review_enabled: boolean
  // Absent key = that agent inherits the review model.
  agent_models: Partial<Record<HarnessAgentKey, string>>
  /** Set only on the three VENDOR built-ins ('anthropic' | 'openai' | 'google').
      Lets a picker show a connection status per row and default from what the
      user connected. Empty on legacy tier harnesses and on customs. */
  provider?: string
  /** Whether a human picks this by hand. False for the legacy Fast/Balanced/
      Quality (still resolvable, so old projects keep working) and for quick_fix,
      which the comment-fix workflow stamps per ticket. */
  listed?: boolean
}

export interface HarnessInput {
  name: string
  description: string
  worker_model: string
  review_model: string
  /** '' clears a stored effort (the slot's model has no thinking levels or the
      user never picked one); a value must be in the model's reasoning_levels. */
  worker_effort: string
  review_effort: string
  premap_enabled: boolean
  arch_review_enabled: boolean
  agent_models: Partial<Record<HarnessAgentKey, string>>
}

export interface HarnessList {
  harnesses: Harness[]
  models: HarnessModel[]
  /** FB-24: the concrete model a project-default chat send runs on, resolved by
      the server (same function the send uses). '' = nothing this project connected can
      answer: the composer does not send. Optional because an older server omits it —
      the composer treats absence as "don't claim a name". */
  chat_default_model?: string
  /** False when the project chose no AI: no surface without its own pick may run. */
  ai_chosen?: boolean
  /** Whose key acts per provider: the project's, just me (`workspace`) or the team's (`team`). */
  key_sources?: Record<string, import('../../utils/keyLookup').KeySource>
  team_workspace?: { id: number; name: string } | null
  /** The `runtime` values whose chat turn APPLIES the effort level a send carries
      (`devtools/api/chat_modes.py` `chat_effort_runtimes`). A laddered row outside it draws
      no dial in chat. Absent from a server that predates it: every ladder is drawn. */
  chat_effort_runtimes?: string[]
  /** The `runtime` values a chat turn runs on THIS server for THIS project — the chat
      picker's roster, decided by the server that will run the turn
      (`devtools/api/chat_modes.py` `chat_runtimes`). Absent only from a server that
      predates it. */
  chat_runtimes?: string[]
}

export interface DecisionOption { id: string; provider: string; label: string; model: string }

export interface Project {
  id: number
  name: string
  github_repo: string
  // The repo's default branch (ProjectOut emits it on both backends).
  default_branch?: string
  // Deprecated tier ('low' | 'medium' | 'high') — kept for pre-harness backends.
  intelligence_level: string
  // The assigned harness (replaces intelligence_level). Older backends omit both.
  harness_id?: string | null
  harness_name?: string | null
  reasoningbank_mode?: string
  // 'pr' (open a PR after pushing) | 'branch' (push the branch only). Cloud backend may omit.
  delivery_mode?: string
  // 'account' (post reviews under the project's own GitHub user) | 'bot' (post as varic-bot).
  review_identity?: string
  // UX preview (web backend only — older/desktop backends omit it): optional route
  // hints ('name=/route' / bare '/route', comma/newline separated). Extraction itself
  // boots the connected repo (cage-only — no URL setting anymore).
  // FB-5 Phase 3 — Settings › Naming. The project's own branch / PR-title templates.
  // '' is a real value meaning "inherit varic's built-in default" (same idiom as
  // provider_pin), NOT "no name". Older backends omit both.
  branch_template?: string
  pr_title_template?: string
  rulebook_enabled: boolean
  // Whether varic tries the setup by itself once the project is created. It does NOT gate
  // the "How to run" surface — that is always there. Older backends omit it.
  setup_enabled?: boolean
  created_at: string
  updated_at: string
  // 'local' | 'cloud'. Cloud backend may omit it.
  execution_mode?: string
  // How it pays for Claude.
  model_access?: 'api_key' | 'subscription'
  /** The router's and auto-approvals' decision model; '' = automatic. Older backends omit it. */
  decision_model?: string
  /** The Decisions APIs decision_model may name, in the order Automatic prefers them. */
  decision_options?: DecisionOption[]
  /** Whose AI accounts it spends (Settings › AI): its workspace's, or its own keys first. */
  ai_source?: 'workspace' | 'own'
  agents?: string[] // its agents' names: Delete asks what becomes of them in its one dialog
  card_agents?: string[] // the ones its card lists: all but the app's own ready-to-chat General
  /** A project on this computer: the folder it works in. */
  folder?: string
  // Every cloud project belongs to exactly one workspace. Desktop-local projects
  // have no workspace, so both are optional here.
  workspace_id?: number | null
  workspace_name?: string | null
  // Where the workspace's cloud work runs: 'box' | 'fleet' | 'held'. Local projects omit it.
  runs_on?: string
  is_owner?: boolean
}

// ── Settings › Naming: the server-rendered dry-run (FB-5 Phase 3 D7) ─────────
// POST /projects/{id}/naming/preview/, served identically by both planes. It carries
// the DEFAULTS and the VARIABLE LIST as well as the rendering, because the pane
// hardcodes neither: a `runner/{type}/{slug}-{id}` written into a .tsx would be a
// fourth copy of a constant that already lives in `branch_naming.py` and its
// orchestrator mirror, and shipping a sixth variable would become a frontend change.

export interface NamingVariable {
  /** The literal token, braces included — `{slug}`. */
  token: string
  /** One noun phrase, the server's wording. Chip tooltip + popover row. */
  meaning: string
  /** Whether this one renders to nothing at some mint sites (a stream is often
   *  created before its tickets). The pane names these in the help popover. */
  can_be_empty: boolean
  in_branch: boolean
  in_pr_title: boolean
}

export interface NamingBranchPreview {
  valid: boolean
  rendered: string
  /** The template placed no `{id}`, so the mint appended one. */
  id_auto_appended: boolean
  /** Char offset of that appended fragment in `rendered`. The pane must slice by this
   *  and never string-search: the token can legitimately appear in the user's own text. */
  id_start: number | null
  /** The `{ticket}`-empty variant, or null when it renders identically. */
  rendered_no_ticket: string | null
  /** This template can say nothing about a session, so the mint uses its own name. Not
   *  an error — a mint never rejects it, so neither does a save. */
  falls_back_to_default: boolean
  /** The refusal, when `valid` is false. The pane renders it verbatim. */
  detail: string | null
}

export interface NamingTitlePreview {
  valid: boolean
  rendered: string
  detail: string | null
}

export interface NamingPreview {
  sample: { title: string; ticket: string; id_token: string; date: string }
  defaults: { branch: string; pr_title: string }
  variables: NamingVariable[]
  branch: NamingBranchPreview
  pr_title: NamingTitlePreview
}

// ── Knowledge base v1 — product intent (VERTICALS_TO_KNOWLEDGE_PLAN §2.4) ─────
// Maintainer-authored knowledge: what the product is, who it's for, deliberate
// non-goals. Conventions live in the Rulebook; run-learned lessons live in
// ReasoningBank. Per project (D13); v1 entries are blessed at create (D6).

/** Cap defaults. The server owns the real numbers and returns them on the list
 *  response; these are the fallback for a backend that doesn't send them yet. */
export const KB_MAX_ENTRIES = 30

export const KB_MAX_INJECT_CHARS = 4800

/** One entry = one sentence-ish. Mirrors ProjectKnowledge.text max_length=300. */
export const KB_MAX_ENTRY_CHARS = 300

export type KnowledgeStatus = 'blessed' | 'proposed' | 'retired'

export interface KnowledgeEntry {
  id: number
  text: string
  status: KnowledgeStatus
  position: number
  created_at?: string
  updated_at?: string
}

/**
 * What the last run of a ticket ACTUALLY got injected — RunJob.injected_context,
 * stamped at claim (§2.4). The Knowledge tab shows what is STORED; this shows what
 * was USED, and the two are deliberately separate: an edit that silently changes
 * nothing is exactly how shadow mode lost trust.
 *
 * Absent ≠ empty. A missing field means "not recorded" (older run/backend); empty
 * arrays mean "nothing was injected". The UI must never conflate the two.
 */
export interface InjectedContext {
  kb_ids?: number[]
  lesson_ids?: string[]
  /** Optional echo of the entry texts as rendered. Ids alone can't NAME an entry
   *  that has since been retired or reworded. */
  kb_texts?: string[]
}

export interface RunStatusOut {
  id: number
  status: string
  completed_at: string | null
  injected_context?: InjectedContext
}

export type WorkspaceRole = 'owner' | 'admin' | 'member'

// The signed-in user's OWN standing in a workspace. Only 'active' grants anything:
// 'invited' is someone else's claim on you that you haven't accepted, 'requested'
// is your ask that an admin hasn't approved, 'suspended' is access an admin took
// away (the row survives, which is what makes it restorable). None of the three may
// be treated as membership — GET /workspaces/ returns every row unfiltered.
export type WorkspaceStatus = 'active' | 'invited' | 'requested' | 'suspended'

export interface Workspace {
  id: number
  name: string
  slug: string
  role: WorkspaceRole
  status: WorkspaceStatus
  member_count: number
  discoverable: boolean
  // Exactly one workspace is active at a time; it's where a write with no explicit
  // workspace_id lands.
  is_active: boolean
  // The default harness every project here runs unless it picks its own; null when none.
  harness_id?: string | null
  harness_name?: string | null
}

// GET /workspaces/{id}/ai-keys/: which providers the workspace holds a key for.
export interface WorkspaceKeys {
  workspace: string
  can_edit: boolean
  keys: { provider: string; label: string }[]
  chatgpt_account?: string
  /** Whether a Claude subscription token may be saved here (the desktop app). */
  subscription_store?: boolean
}

// A stranger's view of a workspace — deliberately thin. No members, no owner, no
// project count, and `member_bucket` is a coarse string ('10+ members') rather than
// a number, so search can't be used to size a company.
export interface WorkspaceSearchResult {
  id: number
  name: string
  slug: string
  member_bucket: string
  join_policy: string
}

// SOMEONE ELSE's standing in a workspace, as seen on the roster — not the caller's
// (that's WorkspaceStatus). 'active'/'suspended' land in `members`, 'requested' in
// `requests`; an invited person has no membership row yet and shows up under
// `invitations` instead.
export type WorkspaceMemberStatus = 'active' | 'suspended' | 'requested'

// A person on the roster. Deliberately no role: owner/admin/member exist in the
// data but change nothing anyone can do and no endpoint can set one, so a role
// column would advertise a permission model the backend does not have.
export interface WorkspaceMember {
  user_id: number
  username: string
  email: string
  status: WorkspaceMemberStatus
  joined_at: string
}

// A pending invitation — one email to one person, redeemable only by that address.
// There is no shareable link and nothing here to copy.
export interface WorkspaceInvitation {
  id: number
  email: string
  // '' if the inviting account is gone.
  invited_by: string
  created_at: string
  expires_at: string
  // Past its 7-day window. Still listed and still revocable — it just can't be
  // redeemed, so show it as dead rather than hiding it.
  expired: boolean
  // Admin-only; null when expired or the caller isn't an admin.
  invite_url?: string | null
}

// The Teams pane in one read. Members, requests and invitations arrive together
// because they answer one question ("who is in Acme, and who is trying to be") —
// three round-trips would let the counts disagree with each other.
export interface WorkspaceRoster {
  id: number
  name: string
  slug: string
  // ACTIVE members only. Suspended people are in `members` but not in this count.
  member_count: number
  // The only thing that decides whether admin controls render. Any active member
  // may read the roster, so its presence proves nothing about what they may do.
  is_admin: boolean
  // False on a server with no mail provider: a copied link is then the only delivery.
  email_enabled: boolean
  // Active AND suspended together — split on `status`.
  members: WorkspaceMember[]
  // Join requests waiting on an admin: the only thing on this screen that is
  // blocking someone.
  requests: WorkspaceMember[]
  invitations: WorkspaceInvitation[]
}

/**
 * Mirrors `UserOut` (services/backend/devtools/schemas/auth.py) — what `/api/devtools/me/`
 * answers. ONE definition on purpose: this shape had been written out three separate ways
 * (`Me` in SettingsPage, an inline shape in WorkspaceSwitcher, `MeOut` in the control panel),
 * which is how `email_verified?` ends up known to one caller and invisible to the next.
 */
export interface MeOut {
  id: number
  // Still on the wire (the backend keeps it as an internal handle, set to the email on
  // signup) but never shown: email is the only identity a human has here.
  username: string
  email: string
  is_staff?: boolean
  // Defaulted true by the backend for accounts that predate verification, so an absent
  // field never nags someone about an address nobody asked them to confirm.
  email_verified?: boolean
  // Chat modes THIS deployment's loop can actually honor. Absent from a server that
  // predates the advertisement, which is the honest answer "I have never heard of them".
  chat_modes?: string[]
  // Whether this DEPLOYMENT can work out how to run a project at all — it needs a sandbox,
  // and the sandbox is a deployment-level switch. Asked here because the create modal has no
  // project to ask about yet; the per-project `/setup/status/` answers the other half.
  // Absent means "a deployment that predates this", and not offering is the safe direction.
  setup_cage?: boolean
}

/** A freshly minted extension token. Both fields are optional: a backend older than the
 *  connect page answers without `account`, and a response with no `token` is a failure the
 *  caller must catch rather than a shape violation. */
export interface Minted {
  token?: string
  account?: string
}

export interface SignupResult {
  id: number
  username: string
  email: string
  verification_required: boolean
  // ONLY set when the server runs with the dev email bypass on — never in prod.
  // Absent means "check your inbox", not "verification is optional".
  dev_code?: string | null
}

// Its own file: this one is at the size ceiling.
export type { CredentialStatus, ModelAccessOptions } from './credentialTypes'

// Per-project app-env status — KEY NAMES only, values are NEVER echoed (write-only,
// encrypted at rest on the backend). `keys` is sorted server-side.
export interface AppEnvStatus {
  keys: string[]
  count: number
}

export interface RunnerInstanceOut {
  state: string
  up: boolean
  // backend emits the string 'up' | 'absent' (was mistyped boolean).
  desired: string
  desired_generation: number
  observed_generation: number
  systemd_active: boolean
  healthy: boolean
  last_status_at: string | null
  last_error: string
  host: string
  slug: string
  attempt: number
  max_attempts: number
  next_retry_at: string | null
  status_label: string
  can_retry: boolean
  // A human's standing instruction: '' = follow policy, 'stopped' = someone stopped it and
  // it stays stopped. Optional because the LOCAL runner snapshot is normalised into this
  // same shape by runnerStatus.ts and has no such concept.
  override?: string
  override_by?: string
  override_at?: string | null
  // Live one-liner of what the runner is doing now (idle / running ticket /
  // merge-op). Owner-facing only — '' on fleet/observed responses + older payloads.
  activity?: string
}

export interface RulebookOut {
  system_md: string
  user_md: string
  export_cache: string
  export_hash: string
  scan_state?: string  // none | pending | scanning | ready | failed
  scan_error?: string  // failure reason when scan_state === 'failed'
  // A server-authored sentence for the current state — 'Queued', 'Waiting for GitHub access',
  // 'Waiting for an AI provider', or why no worker can reach this project. Rendered verbatim:
  // the browser must never write the reason a scan is stuck.
  scan_status?: string
  // Server-computed: this pending row has sat unclaimed long enough that a rescan is offered.
  // NOT derived here — the client clock is not the server's, and the gate that accepts the
  // press lives on the server.
  pending_stale?: boolean
}

export interface ReasoningBankTopLesson {
  title: string
  kind: string
  agent: string
  confidence: number
  hit_count: number
  helped_count: number
  miss_count: number
}

export interface ReasoningBankStats {
  mode: string
  active: number
  retired: number
  total: number
  avg_confidence: number
  hit_total: number
  helped_total: number
  miss_total: number
  usefulness: number
  recurred_rate: number
  created_last_7d: number
  created_last_30d: number
  by_kind: Record<string, number>
  top_lessons: ReasoningBankTopLesson[]
}

// ── Chrome-extension site origins (CHROME_EXTENSION_ARCHITECTURE §2.1) ───────
// The origin→project map. This is the AUTHORIZATION BOUNDARY the extension's build
// submission resolves through, not a convenience: the extension token identifies a
// human, and the page's origin is what selects the project a build is filed against.

export interface SiteOrigin {
  id: number
  origin: string
  default_branch: string
  /** Set only once ownership was actually proven. v1 never sets it, so the UI says
   *  "claimed" and must never imply "verified". */
  verified_at: string | null
  created_at: string
}
