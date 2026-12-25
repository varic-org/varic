export interface ConversationSummary {
  id: string
  latest_activity: string
  preview: string
  last_agent_snippet?: string | null
  message_count: number
  title: string | null
  model: string
  pinned: boolean
  // Which of the project's sources this conversation's turns may consult, as connection
  // ids. ABSENT/null is not "none" — it is "nobody narrowed it", i.e. every source,
  // including one connected after this conversation started. `[]` really is none.
  sources?: string[] | null
  // R560: private to its author until shared. `mine` false = a teammate's shared chat,
  // read-only here (copy it to carry on). A null `project_id` is a workspace chat.
  project_id?: number | null
  visibility?: 'private' | 'shared'
  mine?: boolean
  author?: string
}

// Where a chat lives: a project (its id), or a workspace with no project (the workspace AI
// Chat). A bare number keeps every project caller as it was.
export type ChatScope = number | { workspaceId: number }

/** Another project a chat may read (`GET …/chat/projects/`). `id` is what a tick sends:
 *  `project-<id>`, never a connection id. */
/** One project the Sources picker offers (`devtools/chat_projects.py`). `online` false is
 *  listed, greyed, and never ticked. */
export interface ChatProjectRow { id: string; name: string; repo: string; online?: boolean }
/** The picker's Projects rows. */
export interface ChatProjectsOut { projects: ChatProjectRow[] }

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
  /** A question whose reply the person stopped: no reply was written for it. */
  stopped?: boolean
  /** Read by someone other than its author: the limited connections it used that the reader
   *  may not use. Then `content` is blank. */
  hidden_by?: string[]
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
