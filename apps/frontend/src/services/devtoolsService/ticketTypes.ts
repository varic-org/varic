import type { NamingBranchPreview } from './projectTypes'

// The ticket wire shape. It lived in `src/types/` until the service layer's own response
// types were being imported UP out of a page-level folder — `ticketsApi.ts` reaching into
// `../../types` for the row it returns. A response shape belongs beside the call that
// answers with it, which is what every other `*Types.ts` in this folder already does.
export type DeliveryFailureKind =
  '' | 'branch_refused' | 'commit_refused' | 'push_refused' | 'name_taken' | 'auth' | 'network' | 'pull_request' | 'other'

export interface TicketRow {
  id: string
  type: 'backend' | 'frontend' | 'fullstack'
  status: 'ready' | 'queued' | 'in_progress' | 'done' | 'blocked'
  prerequisites: string[]
  what_to_do: string
  acceptance_criteria: string[]
  notes: string
  raw_markdown: string
  started_at: string | null
  // Board ordering (newest first). Optional: older backends omit it, and the board
  // falls back to server order rather than parsing ids.
  created_at?: string
  // Computed at completion from the run's touched paths; display-only hint, never
  // authoritative and never editable (VERTICALS_TO_KNOWLEDGE_PLAN §2.3).
  domain_tag?: string
  runner_branch?: string
  last_cost_usd?: number | null
  last_turns?: number | null
  last_run_note?: string
  /** Why a done ticket was not reviewed, in the server's sentence. ''/absent = it was. */
  review_note?: string
  /** A queued ticket the workspace's issue-key rule holds: why, before any model ran. */
  held_reason?: string
  /** A stop was asked for and the runner has not reported yet. Absent on an older backend. */
  stop_requested?: boolean
  // The PR the latest run opened; '' when none. Older backends omit it.
  pr_url?: string
  stream_id?: number | null
  /** Whether the latest finished run's work reached its branch/PR. 'failed' = the work is
   *  done and committed but was NOT delivered (push rejected); `delivery_note` is the
   *  server's reason sentence. 'pending' = committed, and its run has not pushed yet.
   *  Absent on a backend that does not report delivery. */
  delivery_state?: '' | 'pending' | 'delivered' | 'failed'
  delivery_note?: string
  /** Why GitHub refused (`delivery_state === 'failed'` only; ''/absent = a legacy job). The
   *  board picks its one primary action from this and never reads `delivery_server_text`. */
  delivery_failure_kind?: DeliveryFailureKind
  /** GitHub's own words, trimmed to read; '' when there are none. */
  delivery_server_text?: string
  /** The branch name the failed push used. */
  delivery_tried_name?: string
  /** A "Push under a different name" is with the runner under this name; '' otherwise. */
  delivery_pending_name?: string
  /** What the latest run's dollar figure IS: plan usage, or money charged to a key. '' =
   *  no finished run, or a backend that does not say — fall back to the project's choice. */
  cost_basis?: 'plan' | 'spend' | ''
}

/** Push under a different name, checked before it is sent. Writes nothing. */
export interface DeliverAsCheck {
  valid: boolean
  detail: string | null
  /** The pattern the typed name implies; null when nothing in it varies per Workstream
   *  (or when a pattern was sent to be previewed instead). */
  suggested_template: string | null
  /** The sentence a pattern with a fixed number in it owes. */
  template_note: string | null
  template_preview: NamingBranchPreview | null
  /** Saving a pattern is the project owner's or a workspace admin's; others don't see it. */
  can_save_pattern: boolean
  /** The typed name carries an issue key: the rule it suggests requiring. Older backends omit it. */
  suggested_rule?: { pattern: string; required_in: string[] } | null
}
