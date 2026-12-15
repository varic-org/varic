// The id is allocated server-side from the lane counter (§2.1) — the client never
// proposes one.
export interface NewTicketForm {
  type: string
  prerequisites: string[]
  what_to_do: string
  acceptance_criteria: string[]
  notes: string
  conversation_id?: string
  stream_id?: number | null  // Streams: the active stream's board this ticket belongs to (null = General).
}

export interface ConversationSummary {
  id: string
  latest_activity: string
  preview: string
  message_count: number
  title: string | null
  model: string
  pinned: boolean
  // Streams UX redesign: last assistant message (~120 chars) for the Home stream-card
  // snippet; absent/null on older backends — fall back to `preview` (first user message).
  last_agent_snippet?: string | null
  // Which of the project's sources this conversation's turns may consult, as connection
  // ids. ABSENT/null is not "none" — it is "nobody narrowed it", i.e. every source,
  // including one connected after this conversation started. `[]` really is none.
  sources?: string[] | null
  // R560: private to its author until shared. `mine` false = a teammate's shared chat,
  // read-only here (copy it to carry on). A null `project_id` is a workspace chat.
  project_id?: number | null
  visibility?: 'private' | 'shared'
  mine?: boolean
  /** Desktop landing chat: its hosted copy's id, whether some of it has not reached that copy
      yet, and a hosted chat with no copy here (`cloud:<id>`). Addendum W. */
  cloud_id?: string | null
  unsynced?: boolean
  hosted_only?: boolean
  sync_note?: string
  author?: string
}

// Where a chat lives: a project (its id), or a workspace with no project (the workspace AI
// Chat). A bare number keeps every project caller as it was.
export type ChatScope = number | { workspaceId: number }

/** Another project a chat may read (`GET …/chat/projects/`). `id` is what a tick sends:
 *  `project-<id>`, never a connection id. */
/** One project the Sources picker offers (`devtools/chat_projects.py`). `mode` is the Projects
 *  page's pill; `online` false is listed, greyed, and never ticked. */
export interface ChatProjectRow { id: string; name: string; repo: string; mode?: 'cloud' | 'local'; online?: boolean }
/** The picker's Projects rows, and the team server's name when it did not answer. */
export interface ChatProjectsOut { projects: ChatProjectRow[]; unreached: string }

export const isWorkspaceScope = (scope: ChatScope): scope is { workspaceId: number } =>
  typeof scope !== 'number'

// One string per scope, for a key: project 7 and workspace 7 are different chats.
export const scopeKey = (scope: ChatScope): string =>
  isWorkspaceScope(scope) ? `ws:${scope.workspaceId}` : `p:${scope}`

// Attachment sent up on a chat turn (F12). data_b64 is the raw file bytes, no data-URI prefix.
export interface OutgoingAttachment {
  kind: 'image' | 'file'
  media_type: string
  name: string
  data_b64: string
}

// Attachment as it comes back on a persisted message. url is the project-scoped serve route.
export interface AttachmentOut {
  id: string
  kind: 'image' | 'file'
  media_type: string
  name: string
  size: number
  url: string
}

export interface MessageOut {
  id: string
  role: 'user' | 'assistant' | 'system'
  content: string
  timestamp: string
  extracted_ticket_id?: string | null
  /** Does a plan ROW exist for this message? Sent by both planes. The metadata fence in
      the bytes is not evidence — it proves the model emitted a plan, not that one was
      stored, so a card derived from it could open a pane that 404s. Optional so a
      server predating the field still works. */
  has_plan?: boolean
  highlighted: boolean
  tokens_input?: number | null
  tokens_output?: number | null
  cost_usd?: string | number | null
  model_used?: string | null
  attachments?: AttachmentOut[]
  /** What this answer consulted, as the done frame reported it (R410). The RELOAD half of
      the account: the done frame is gone after a refresh, so an answer whose sources line
      must survive one has to read it off its own row. Optional on both sides — a host that
      does not persist it sends nothing and the line simply does not render, which is the
      honest reading of "we no longer know". */
  sources?: DoneFrameSources | null
  /** Why a Plan or Review turn came back without its card — the done frame's `shape_miss`,
      kept on the row so the notice survives a reload. Absent or null on every other turn. */
  shape_miss?: DoneFrameShapeMiss | null
  /** A question whose reply the person stopped: no reply was written for it. */
  stopped?: boolean
}

export interface CompactionPoint {
  through_id: string
  summary: string
}

/** How full a conversation's context is for `model` (done frame, transcript, estimate, compress).
 *  `window` null = the model's window is unknown; `threshold` = where compression kicks in. */
export interface ChatContext {
  used: number
  window: number | null
  threshold: number
  model: string
  /** The model's display name; absent from an older server. */
  model_label?: string
  compressed: boolean
  compressed_pending: boolean
  can_compress: boolean
  /** Why Compress now cannot run: 'short' = too little history, 'minimal' = already as small as
   *  this model allows. Null when it can; absent from an older server. */
  compress_block?: 'short' | 'minimal' | null
}

/** What sending on another model would do to this conversation's history. */
export type ContextAction = 'compress' | 'restore' | 'none'

// ─── Plans ─────────────────────────────────

// Appended to the chat done frame when — and only when — the turn produced a plan.
// `plan_id` IS the assistant message's id (chat.py _plan_from_turn), which is what
// the plans endpoint is keyed by.
export interface DoneFramePlan {
  plan_id: string
  title: string
  revision: number
  degraded: boolean
  degraded_reason: string
}

// Appended to the chat done frame when — and only when — a REVIEW turn's terminal
// ```varic-review fence parsed (chat.py _review_from_turn). A review writes nothing, so
// `review_id` is simply the assistant message's own id: it is what the extract flow seeds
// "Draft fix tickets" from.
//
// `findings: 0` is PRESENT and MEANINGFUL — the review ran and found nothing to fix. The
// absence of the whole key is the other thing entirely (a degraded fence ⇒ ordinary
// prose), which is why nothing may branch on `review?.findings` being falsy.
export interface DoneFrameReview {
  review_id: string
  findings: number
  files_reviewed: string[]
}

// Appended to the done frame when a PLAN or REVIEW turn produced NO parsable fence — the
// exact case `plan` / `review` are absent for. The answer is fine and renders as prose; this
// key is the only thing that says why no card came with it. Without it a person comparing two
// models sees cards from one and prose from the other and reads a delivery difference as a
// quality one. Absent on every other turn, and on any host that does not send it.
export interface DoneFrameShapeMiss {
  mode: 'plan' | 'review'
  /** The server's own machine-ish reason ('no_fence', …) — carried, never shown as the sentence. */
  reason: string
  /** The catalog model id that actually ran this turn. */
  model: string
}

// Rides the done frame for a project that HAS connections carrying an address — and ONLY
// then. `used` is what was dialled AND answered, so `[]` is a real and load-bearing value
// ("this project has sources; this turn reached none of them") while the key's ABSENCE is
// the other thing entirely ("this project has no sources"). Nothing may collapse the two:
// see ChatTab/sourcesConsulted.ts, which is where that decision is made once.
export interface DoneFrameSources {
  used: string[]
  /** Tools the SERVERS declared and this read-only turn withheld. Omitted when empty, so a
      turn with nothing to report is byte-identical to the frame that shipped before. */
  refused?: { name: string; reason: string }[]
  /** Sources that could not be asked at all — turned off, expired, dropped mid-turn. A
      source that failed says so rather than being silently absent from `used`. */
  unreached?: { name: string; reason: string }[]
  /** Every call this turn made, in order — what lets a row say what its source was ASKED. */
  calls?: { source: string; tool: string; ms: number }[]
  /** HOW the model asked, when that was not its server's native tool-calling wire. ABSENT
      means native, which is every turn that shipped before the prompted protocol. */
  protocol?: { name: string; reason: string; followed: boolean }
  /** The files this turn WROTE (`write_output`, R412). It rides the sources account rather
      than a key of its own because that key already answers "what did this turn do besides
      write prose", and both planes persist it onto the assistant row — so the live frame
      and a reload hand the renderer the same bytes. A stored file is the attachment shape;
      one the store REFUSED carries `name` + `error` and NO url, because the model has
      already told the person it exists and a link that 404s is the one failure this
      feature cannot have. */
  files?: (AttachmentOut | { name: string; error: string })[]
}

// Which artifact an extraction is seeded from. MUTUALLY EXCLUSIVE by contract (chat.py
// _extract_prep: plan wins if both arrive) — two authoritative source blocks in one prompt
// is the documented "bigger context hurts" failure, and the model would have no way to
// know which one the human blessed. Neither = today's whole-transcript extract.
export interface ExtractSource {
  planId?: string
  /** The revision the pane had loaded when the human pressed Build. Sent so the server
      can refuse a Build whose plan moved underneath the drafts. Omitted by older
      clients, and the server then falls back to the unguarded read. */
  planRevision?: number
  /** The plan document the pane was showing at Build. Guards the bytes, which the
      revision cannot: an external editor edit moves one and not the other. */
  planContent?: string
  reviewId?: string
}

// The plan artifact itself. `path` is where the platform wrote it in the repo;
// on a degraded turn it wasn't written at all and `degraded_reason` says why.
export interface PlanDetail {
  message_id: string
  title: string
  content: string
  revision: number
  path: string | null
  degraded: boolean
  // MACHINE token (not_materialized | no_repo_path | file_missing | unreadable |
  // write_failed), never a sentence — the pane maps it to copy. Always null on cloud.
  degraded_reason: string | null
  built: boolean
  // CLOUD-ONLY, additive: who saved last. It is what lets a 409 name the teammate whose
  // save refused yours (R144). Absent on the local plane — one person, no name to give.
  updated_by?: string
}

export interface ExtractedTicket {
  local_id?: string | null
  what_to_do: string
  acceptance_criteria: string[]
  prerequisites: string[]
  notes: string
  /** A key the workstream's chat wrote for this work; ''/absent = none (always, in General). */
  issue_key?: string
  /** The workstream has no implementing issue yet: the draft offers to link `issue_key`. */
  issue_offer?: boolean
}

/** One reason `/tickets/batch/` would refuse a batch, addressed to a field of ONE draft.
 *  `ticket_index` indexes the tickets array that was SENT (null = the batch as a whole);
 *  `value` is the offending entry, which is what lets the UI mark the chip rather than
 *  print a sentence. `message` is the server's own guidance, shown verbatim. */
export interface TicketBatchProblem {
  ticket_index: number | null
  field: string
  value: string
  message: string
  kind: 'cross_lane' | 'duplicate_local_id' | 'unknown_symbol' | 'cycle' | 'stream_closed' | 'invalid'
}

export interface DevConsulStreamCallbacks {
  onText: (chunk: string) => void
  onError: (error: string) => void
  onDone: () => void
}

export interface CreatedMessage {
  id: string
  role: string
  content: string
}
