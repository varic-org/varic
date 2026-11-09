// The ticket wire shape. It lived in `src/types/` until the service layer's own response
// types were being imported UP out of a page-level folder — `ticketsApi.ts` reaching into
// `../../types` for the row it returns. A response shape belongs beside the call that
// answers with it, which is what every other `*Types.ts` in this folder already does.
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
  /** A stop was asked for and the runner has not reported yet. Absent on an older backend. */
  stop_requested?: boolean
  // The PR the latest run opened; '' when none. Older backends omit it.
  pr_url?: string
  stream_id?: number | null
  /** Whether the latest finished run's work reached its branch/PR. 'failed' = the work is
   *  done and committed but was NOT delivered (push rejected); `delivery_note` is the
   *  server's reason sentence. Absent on a backend that does not report delivery. */
  delivery_state?: '' | 'delivered' | 'failed'
  delivery_note?: string
  /** What the latest run's dollar figure IS: plan usage, or money charged to a key. '' =
   *  no finished run, or a backend that does not say — fall back to the project's choice. */
  cost_basis?: 'plan' | 'spend' | ''
}
