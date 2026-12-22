// A Stream is a durable per-objective workspace (backed by a RunSession). See STREAMS_PLAN.md.
/** The commit Ship last sent from a chat-built workstream, when, and its pull request ('' = none). */
export interface StreamShipped { sha: string; at: string; pr_url: string }

/** A chat-built workstream's chat and where its work stands. */
export interface StreamBuild {
  agent_id: number
  session: number
  shipped: StreamShipped | null
  /** What Ship does: opens a pull request, or puts the work on the workstream's branch. */
  ships: 'pr' | 'branch'
  /** The revert or ship under way. */
  busy: 'revert' | 'ship' | null
  /** Why the last revert or ship failed. '' = it did not. */
  error: string
  /** Its chat right now: a reply is running, or one waits for the person's approval. */
  activity?: 'working' | 'waiting' | null
  /** Why the workspace's ticket rule holds it: nothing is sent or shipped. '' = it does not. */
  held?: string
  /** How its chat asks before a step. */
  approvals?: 'ask' | 'auto' | 'all'
}

export interface Stream {
  id: number
  name: string
  status: 'active' | 'closed'
  base_branch: string
  // FB-3: per-stream ship target. target_branch is resolved (falls back to default_branch);
  // is_branch_target is true when the target differs from the project default.
  target_branch: string
  default_branch: string
  is_branch_target: boolean
  // FB-27/FB-30: true when base_branch is a branch the USER owns — varic commits onto it and
  // delivers by pull request instead of fast-forwarding the target onto it.
  user_owned_branch?: boolean
  // 'delivering': a Retry delivery is with the runner (push + pull request, no model run).
  merge_state: 'idle' | 'syncing' | 'conflict' | 'shipping' | 'delivering' | 'shipped' | 'shipped_to_branch'
  behind_count: number
  conflict_detail: string
  conflict_options: string[]
  merge_note?: string  // plain-language reason the last merge-op (e.g. ship) didn't complete; absent/'' when clean
  ticket_count: number
  done_count: number
  running: boolean
  created_at: string
  closed_at: string | null  // set when the stream closed (shipped/archived); null while active
  /** Finished tickets whose work never reached the branch or pull request. Absent/0 = none. */
  undelivered_count?: number
  /** Finished tickets no reviewer reached a verdict on; they are in done_count too. */
  unreviewed_count?: number
  /** A queued ticket here is held by the workspace's issue-key rule: why. ''/absent = none. */
  held_reason?: string
  /** Held because its branch predates the key, with a refused delivery: push that delivery
   *  under this keyed name (Push under a different name). null/absent = nothing to push. */
  keyed_push?: { ticket_id: string; branch: string } | null
  /** The server's sentence for a ship that stopped short of the remote ("Shipped on this
   *  computer; PR #2 is still open; main is 1 commit ahead of origin"). ''/absent = plain ship. */
  ship_note?: string
  /** Its implementing issue; null/absent = none, and then no issue UI anywhere. */
  issue?: StreamIssue | null
  /** Create/link responses only: the tracker failed, so the issue part did not happen. '' = fine. */
  notice?: string
  /** Built by chatting. null/absent = built from tickets. */
  build?: StreamBuild | null
}

/** The tracker in effect (chosen, or detected from the workspace's connections), as the
 *  New-workstream dialog sees it. */
export interface IssueTrackerOffer {
  name: string
  /** One of its tickets in a sentence: "Jira ticket". */
  noun: string
  can_create: boolean
  /** Where new tickets go ('' = Varic could not tell; `ask` says what to ask). */
  scope: string
  /** How a person reads `scope`: `KAN`, or `KAN · acme` with several sites. */
  scope_label: string
  /** Varic picked it from the connections, not an admin. */
  detected: boolean
}

/** A place a tracker's new tickets may go. */
export interface IssueTrackerScope {
  value: string
  label: string
  name: string
}

/** A tracker the dialog asks about, with its places (null = type one). */
export interface IssueTrackerAskOption {
  id: string
  name: string
  noun: string
  /** What its place is called: "Jira project key", "Linear team". */
  scope_label: string
  scopes: IssueTrackerScope[] | null
}

/** The New-workstream dialog's question: the tracker it may offer "create one" in, what to
 *  ask once when Varic can't tell, and whether the workspace requires a ticket key. */
export interface IssueTrackerAnswer {
  tracker: IssueTrackerOffer | null
  ask?: { trackers: IssueTrackerAskOption[] } | null
  required?: boolean
}

export interface StreamIssue {
  key: string
  /** '' = the key is plain text (the workspace has no issue link pattern). */
  url: string
  title: string
  /** false = linked after the branch was named: the key reaches the PR title only. */
  in_branch: boolean
  /** The tracker the key was checked or created in (`jira`, `linear`, `github_issues`); '' = none. */
  tracker?: string
}

// FB-3: the repo's branches for the stream target-branch picker (default first).
export interface BranchesOut {
  default_branch: string
  branches: string[]
}

// ─── Changes (the in-app diff) ────────────────────────────────────────────────
// R120: 'ready' is the only state that carries files. The other three are distinct on
// purpose — 'empty' (the stream really changed nothing), 'shipped' (already merged, so a
// diff is legitimately empty) and 'unavailable' (we could not fetch it) all render as "no
// code on screen", and collapsing them is how a diff view starts lying about a failure.
export type ChangesState = 'ready' | 'empty' | 'shipped' | 'unavailable'

export interface ChangedFile {
  path: string
  /** Set only on a rename — the path this file used to have. */
  old_path: string
  status: 'added' | 'modified' | 'removed' | 'renamed'
  additions: number
  deletions: number
  binary: boolean
  /** R122: false for binary/over-cap files. The rail must not offer a row it cannot fill. */
  patch_available: boolean
}

export interface StreamChanges {
  /** The ref we diff FROM (target_branch, falling back to the project default). */
  base_ref: string
  /** The ref we diff TO — the stream's work branch. NOTE: stored as `base_branch` on the
      stream, which is a naming trap: it is the head of this comparison, never the base. */
  head_ref: string
  /** Consistency stamp — passed back on every file fetch so the server can 409 a stale one. */
  head_sha: string
  state: ChangesState
  /** Plain-language reason, already user-facing. Empty when state === 'ready'. */
  detail: string
  files: ChangedFile[]
  additions: number
  deletions: number
  /** R122: true when more files changed than this list carries. */
  files_truncated: boolean
  /** The true number of changed files; `files` may be a clipped list. */
  files_total: number
  /** '' when the branch is not on GitHub — local streams usually never push, so a compare
      URL would 404. The pane offers the local branch instead of a dead link. */
  compare_url: string
}

export interface FilePatch {
  path: string
  /** Unified diff hunk text; the renderer pairs it into side-by-side rows. */
  patch: string
  /** R122: true when the patch was cut at the cap — never render it as the whole change. */
  truncated: boolean
  head_sha: string
}

/** Fired on `window` when a workstream changed somewhere other than its own header (a chat
 *  linking its ticket): the page re-reads its workstreams. */
export const STREAMS_CHANGED = 'varic:streams-changed'
