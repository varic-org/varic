import React from 'react'
import type { ChatContext, ChatScope, ConversationSummary, ExtractedTicket, ExtractSource, OutgoingAttachment, AttachmentOut } from '../../../services/devtoolsService'
import type { ShapeMiss } from './shapeMiss'
import type { SourcesUsed } from './sourcesConsulted'
import type { TurnFile } from './turnFiles'

// ─── Lifted stream buffer (owned by DevToolsPage) ─────────────────────────────
// In-flight chat/extract state lifted OUT of ChatTab so a stream survives tab /
// stream / view switches (which unmount ChatTab). One buffer per conversation,
// keyed by conversationId in a Map on DevToolsPage. ChatTab reads it back for
// display; the fetch loop that fills it lives in the parent closure so it never
// unmounts. See docs/mocks/stream-from-chat.html + the mic-lift precedent.

export interface StreamBuffer {
  scope: string                  // the project or workspace it belongs to (`scopeKey`) — a switch never re-binds another's
  streamId: number | null        // the stream this conversation belongs to (null = General) — used to re-bind on ChatTab remount
  conversationId: string | null  // the real conversation id once known (null while provisional) — lets a remount adopt the live conversation
  messages: Message[]
  loading: boolean
  toolStatus: string | null
  // Woven trace events for the CURRENT in-flight turn (append-only; liveness
  // statuses filtered out — see trace.ts LIVENESS_STATUSES). Start+result frames
  // pair into ONE step (the loop is sequential — a {kind:'result'} frame resolves
  // the most recent running step); deltas append narration events. On the
  // done/error/stop frame the events move onto that turn's message
  // (Message.trace) so every turn keeps its own trace in-session scrollback;
  // the buffer then resets for the next turn.
  trace: TraceEvent[]
  // Wall-clock the current turn started (send time) — the header's '· Ns'.
  traceStartedAt: number | null
  // The runtime dialect the current turn runs on ('claude' | 'codex' | 'pi' |
  // 'endpoint'), stamped at send from the selected model's catalog row. Gates
  // the non-claude honesty chrome (hollow bullets, no chevrons, footnote)
  // — never sniffed from labels.
  traceRuntime?: string
  streamingProgress: number
  extracting: boolean
  ticketDraft: ExtractedTicket[] | null
  // A failed extract's message, parked like the draft and shown AFTER the transcript. Never
  // put into `messages`: an extract buffer holds no turns, and a non-empty `messages` wins
  // over the server transcript, so the chat used to vanish behind the error.
  extractError?: string | null
  abortController: AbortController | null
  extractAbortController: AbortController | null
  // Explicit New Chat dismisses a finished/idle buffer so remount re-bind won't re-adopt it.
  // Genuinely-live buffers (loading/extracting/draft) still win regardless of this flag.
  dismissed?: boolean
}

// Args ChatTab hands up when it kicks off a chat turn. The parent owns the
// AbortController + delta callbacks; ChatTab only supplies the request payload +
// the optimistic bubbles to seed the buffer.
// The armable chat modes (plan §2). Per-send and ABSENT when unarmed — the same
// honest contract as effort/thinking: a key on the wire means the send really
// carries that capability. Whether a mode CAN be armed right now is context —
// see helpers.chatModes, which is where Review's three states live.
export type ChatMode = 'plan' | 'review'

// A plan produced by a turn. `id` is the originating message id (the plans
// endpoint is keyed by it). `degraded` is known only from the live done frame —
// a reloaded card omits it rather than claiming false.
export interface PlanRef {
  id: string
  title: string
  degraded?: boolean
}

// What a REVIEW turn produced. `id` is the originating message id — the
// `review_id` the extract flow seeds fixes from, exactly as PlanRef.id is the
// plan endpoint's key.
//
// `findings: 0` is a RESULT ("nothing to fix"), never an absence. A turn whose
// review fence did not parse carries no ReviewRef at all and renders as ordinary
// prose — that is the only "no review here" state, and it is why this field must
// never be truthiness-tested through `findings`.
export interface ReviewRef {
  /** Derived from the fence on RELOAD rather than from a live done frame. The gate that
      proves a review actually read the diff (R145) runs per-turn and leaves no durable
      record, so a rehydrated row shows its findings but never offers to draft fixes. */
  rehydrated?: boolean
  id: string
  findings: number
  filesReviewed: string[]
}

export interface StartChatArgs {
  message: string
  model: string
  /** Armed chat mode for this send (chat-modes v1). undefined = unarmed — the
      request carries no mode field at all (the effort/thinking contract). */
  mode?: ChatMode
  /** Reasoning effort for this send (FB-19 round 2). undefined = unarmed — the
      request carries no effort field at all (the honest contract). */
  effort?: string
  /** Extended-thinking toggle (2026-08-10). undefined = unarmed — no field on
      the wire; true only when the sent model has the 'thinking-toggle'
      capability (same honest contract as effort). */
  thinking?: boolean
  streamId: number | null
  attachments: OutgoingAttachment[]
  /** Which sources this turn may consult, as connection ids. undefined = nobody
      narrowed this conversation = every source (same honest contract as effort);
      `[]` is a real choice — consult nothing. */
  sources?: string[]
  /** The sent model's runtime dialect ('claude' | 'codex' | 'pi' | 'endpoint'), from
      the catalog row. Stamped on the buffer to gate the trace's non-claude
      honesty chrome. undefined = unknown → default (claude) chrome, no claims. */
  runtime?: string
  optimistic: Message[]          // [userBubble, emptyAssistantBubble]; a retry sends only the assistant
  retry?: boolean                // a Retry: answers the user bubble on screen, drops the error after it
  priorMessages?: Message[]      // server-loaded history to seed a NEW buffer with, so the live
                                 // buffer (which wins the display) doesn't hide an existing
                                 // conversation's history while/after streaming a new turn
  onDone?: (convId: string, compacted: boolean, context?: ChatContext) => void  // parent re-key done, ChatTab reconciles stats
  onError?: () => void           // a failed first turn may still have made its conversation
}

// ─── Mic props (state owned by DevToolsPage) ──────────────────────────────────

export interface MicProps {
  /** null = a workspace chat, about no project (the workspace AI Chat). */
  projectId: number | null
  /** Where this chat's conversations live: the project, else the workspace. */
  scope: ChatScope
  /** The workspace sharing and copying go through; null until it is known. */
  workspaceId: number | null
  streamId?: number | null   // Streams: scope chat to this stream (null = General)
  // Shipped-stream lock: the selected stream shipped (merge_state === 'shipped') — the
  // composer swaps for a read-only strip, sends/extracts no-op, New Chat is disabled.
  // Defaults to false (General shares this element and must never lock).
  readOnly?: boolean
  isLocal: boolean           // F12: attachments are local-only in v1 — hide the control for cloud projects (strict boolean from isLocalDesktopRunner)
  isRecording: boolean
  micError: string | null
  setMicError: (err: string | null) => void
  isTranscribing: boolean
  committedTextRef: React.MutableRefObject<string>
  handleToggleRecording: (currentInput: string) => void
  chatSetInputRef: React.MutableRefObject<((text: string) => void) | null>
  // Open a stream by id — used by the F6b breadcrumb link an older promote left behind.
  onOpenStream?: (streamId: number) => void
  // The Integrations page. DevToolsPage owns `selectCapability`, so the Sources picker's
  // "nothing connected yet" door is a callback handed down rather than a URL pushed from
  // inside the composer — the shape every other pane's onOpenIntegrations already has.
  onOpenIntegrations: () => void
  // Set while the project's box is offline: the strip above the transcript, and its fix.
  boxOffline?: { onChangeBox: () => void } | null
  // Seed conversation to open when entering a newly-promoted stream.
  seedConversationId?: string | null
  // Lifts the active conversation key (real id, or a provisional 'new:*' key while a
  // brand-new conversation's first turn is in flight) up to DevToolsPage.
  onActiveConversationChange?: (convKey: string | null) => void
  // ── Lifted stream buffer (owned by DevToolsPage) ──
  // convKey is the conversationId, or a provisional key for a brand-new conversation
  // (the server only returns the real id in the done frame; the parent re-keys then).
  getBuffer: (convKey: string) => StreamBuffer | undefined
  // Remount re-bind: given the current stream, return the live (loading/extracting/draft)
  // buffer's key so a remounted ChatTab re-adopts the in-flight conversation. null = none.
  findActiveBufferKey: (streamId: number | null) => string | null
  // Force a re-render after mutating a parent-owned buffer in place (e.g. clearing a draft +
  // appending a success line) — the mutation lives on the parent store, so the parent bumps.
  bumpBuffer: () => void
  // Explicit New Chat: mark this stream's finished/idle buffer as a non-adoption candidate so
  // remount re-bind won't silently re-open it. Live buffers are left untouched (still adopted).
  dismissBuffer: (streamId: number | null) => void
  startChatStream: (convKey: string, args: StartChatArgs) => void
  // `source` seeds the extraction from an artifact instead of the whole transcript:
  // a plan (Build) or a review (Draft fix tickets). The two are mutually exclusive.
  startExtract: (convKey: string, conversationId: string, streamId: number | null,
                 source?: ExtractSource) => void
  stopChatStream: (convKey: string) => void
  // ── Conversation list lifted to DevToolsPage (streams UX redesign) ──
  // The room bar's chat pill ▾ and the adaptive panel render from the SAME list, so
  // the parent owns it. ChatTab reads it, mutates via onConversationsChange, and asks
  // for a server refresh via refreshConversations.
  conversations: ConversationSummary[]
  /** Whose chats `conversations` holds; null until a list has landed. */
  conversationsFor: ChatScope | null
  /** This scope's list is still being fetched: skeletons, never an empty-list message. */
  conversationsLoading: boolean
  onConversationsChange: (updated: ConversationSummary[]) => void
  refreshConversations: () => void
  onPinConversation: (id: string) => void
  // Adaptive panel: hidden while a right pane owns the width (the room bar's chat
  // pill ▾ takes over — same data, no state loss).
  panelHidden?: boolean
  // Open a specific conversation (Home card / pinned chip / chat pill ▾). Consumed
  // once — ChatTab loads it then calls onOpenConversationConsumed.
  openConversationId?: string | null
  onOpenConversationConsumed?: () => void
  // Force a FRESH unbound chat on mount (Home card "＋ New chat") — consume-once, so
  // remount re-bind can't silently re-open an existing conversation instead (F5).
  openFreshChat?: boolean
  onOpenFreshChatConsumed?: () => void
  // Bumped by the room bar's "＋ New chat" (button or pill menu item).
  newChatToken?: number
  // The parent's New-chat request (it bumps the token above). The sidebar's own button
  // goes through it so the room-entry seed sees the claim and does not re-open a chat.
  onNewChat?: () => void
  // A brand-new conversation's buffer was re-keyed provisional → real id in the parent
  // (done frame). A ChatTab that ADOPTED the provisional key (omnibox flow, or a
  // mid-stream remount) re-binds to the real id here.
  lastRekey?: { from: string; to: string } | null
  // ── Plans (chat-modes v1) ──
  // Open a plan in the right-side pane. The pane is a sibling of the whole chat
  // area (DevToolsPage owns the split), so the card hands the plan UP rather than
  // rendering a second pane mechanism inside the transcript.
  onOpenPlan?: (plan: { planId: string; title: string; conversationId: string }) => void
  // planId → the ticket ids Build created from it. Drives the card's
  // "Tickets created → …" state; owned by DevToolsPage because the pane shows it too.
  plansBuilt?: Map<string, string[]>
  // reviewId → the ticket ids "Draft fix tickets" created from it. Drives the review row's
  // "Tickets created → …" state, which REPLACES the CTA so it can't be pressed twice.
  // Session-scoped like plansBuilt (no review_id on tickets yet) — see ReviewCard.
  reviewsBuilt?: Map<string, string[]>
  // The plan the current ticket draft came from (Build), so the batch-create call
  // carries its provenance. null = an ordinary conversation extract.
  /** THIS conversation's live Build claim: the plan id and the revision the human
      approved. Per-conversation (page-global let one chat's approval be credited to
      another chat's plan) and revision-bearing (without it the server's stale-plan
      guard cannot fire). */
  buildingPlan?: { id: string; revision?: number; content?: string } | null
  // The ticket-draft flow created tickets — lets the parent close the loop from a
  // Build that started in the pane.
  onTicketsCreated?: (ids: string[]) => void
}

// ─── Types ────────────────────────────────────────────────────────────────────

// A pending attachment held in composer state before send. Carries the wire-shape
// plus a client-only id and, for images, an object-URL for the thumbnail preview.
export interface PendingAttachment {
  id: string
  kind: 'image' | 'file'
  media_type: string
  name: string
  size: number
  data_b64: string
  objectUrl?: string   // images only — revoked on remove/send
}

export type { OutgoingAttachment, AttachmentOut }

export interface Message {
  role: 'user' | 'assistant' | 'system' | 'error' | 'success' | 'warning' | 'compact' | 'ticket-draft' | 'dev-consul' | 'stream-link'
  /** An error from Extract tickets, not from a chat turn: Retry would resend the chat
      message, so it gets none (the Extract tickets button is the retry). */
  fromExtract?: boolean
  content: string
  payload?: ExtractedTicket[]
  id?: string
  /** Stable client-side identity for a message created in-session (streamed /
      optimistic / error), minted at creation (helpers.mintClientKey) and never
      recomposed. INVARIANT: a rendered message's React key never changes while
      the transcript is mounted — server id first, then this, and the
      positional fallback only for server-loaded rows (which carry ids anyway).
      Without it the provisional→real conversation re-key recomposed the
      positional keys at the done frame, remounting the turn's subtree and
      collapsing its trace. */
  clientKey?: string
  highlighted?: boolean
  tokens_input?: number | null
  tokens_output?: number | null
  cost_usd?: string | number | null
  model_used?: string | null
  // 'stream-link' breadcrumb: the promoted stream this message points at (F6b).
  streamId?: number
  // F12: attachments on a user bubble. url is the server serve-route for persisted
  // messages, or a local object-URL for the optimistic just-sent message.
  attachments?: AttachmentOut[]
  // The mode a USER message was sent under — renders a "→ Plan" stamp under the
  // bubble. Session-only (the wire field is
  // per-send; a reload shows the plan card, which is the durable evidence).
  mode?: ChatMode
  // An ASSISTANT turn that produced a plan. Set from the done frame while live,
  // and re-derived from the message's own varic-plan fence on reload — the card
  // must render identically either way.
  plan?: PlanRef
  // An ASSISTANT turn that produced a review. Same two-path construction as
  // `plan` above, for the same reason: the done frame is gone after a refresh,
  // the fence is not.
  review?: ReviewRef
  // A Plan or Review turn whose reply carried no parsable fence, so neither `plan` nor
  // `review` above exists. Live-only, exactly like `trace`: the done frame is what carries
  // it and a reload has no record, which is honest — the reloaded turn is prose, and prose
  // is what it renders. Validated at the seam (shapeMiss.toShapeMiss), so anything reaching
  // here is renderable.
  shapeMiss?: ShapeMiss
  // WHAT THIS ANSWER CONSULTED (R410). Set from the done frame while live, and re-read on
  // reload from the message's own row (`toClientMessage`) — the same two-path construction
  // as `plan` and `review`, and for the same reason: an account that vanishes on refresh is
  // an account nobody can check. Unlike `trace` this is NOT live-only; `trace` is
  // per-step data no history fetch carries, while this is four words the row can hold.
  // ABSENT = this project has no connected source, and nothing renders. `used: []` is a
  // REAL value with its own sentence — see sourcesConsulted.ts.
  sources?: SourcesUsed
  // WHAT THIS TURN WROTE (R412) — the download row under the answer. Set from the done
  // frame while live and re-read on reload from the message's own account, the same
  // two-path construction as `sources` above; both go through `toTurnFiles`, so a frame
  // and a row carrying the same bytes produce the same row. ABSENT = this turn wrote
  // nothing, and nothing renders — an empty row under an answer is chrome.
  files?: TurnFile[]
  // Per-turn trace (woven step/narration/cap events), attached when the turn's
  // done/error/stop frame lands. In-session only — the history fetch carries no
  // per-step data, so reloaded messages never have this — reloaded history shows
  // NO header, nothing synthesized. On an 'error' message it
  // holds the failed turn's trace, rendered frozen-expanded above the card.
  trace?: TurnTraceData
}

// ─── Per-turn trace model (chat trace redesign, 2026-08-15) ───────────────────
// "The turn is a timeline, the answer is the product": every server frame the
// turn emitted is reachable — header → woven trace → per-step detail.

// 'skipped' joined for the setup run trace: a step the user chose to step over. It is
// rendered MUTED with the words '— skipped', never in danger — skipping is a decision,
// not a failure, and the words carry it so colour never has to.
export type TraceStepState = 'running' | 'done' | 'failed' | 'stopped' | 'skipped'

export interface TraceStep {
  t: 'step'
  /** Start-line label (verb form, 'Reading x...') — or the only label for steps
      that arrive already resolved (thinking, orphan results). */
  label: string
  /** The resolved outcome line ('Found 19 matches (0.1s)') once its result frame lands. */
  resolvedLabel?: string
  /** Full-result detail: grep full output / read facts / thinking text. Absence
      = an inert row (codex, cloud, start-only) — rendered without a chevron. */
  detail?: string
  kind?: 'result' | 'thinking'
  state: TraceStepState
  /** Appended to the row after the state suffix — '(1m 04s)'. Absent = no claim. */
  durationSuffix?: string
  /** REPLACES the words a failed/stopped/skipped row says about itself ('— didn't finish').
      Absent everywhere but the sources account, where a tool withheld on purpose and a
      server that could not be reached each say their own reason and neither one broke. */
  stateSuffix?: string
}

export type TraceEvent =
  | TraceStep
  | { t: 'narration'; text: string }   // one non-final round's prose
  | { t: 'cap'; text: string }         // the structured step-limit notice

export interface TurnTraceData {
  events: TraceEvent[]
  /** Send → done wall-clock. Absent = unknown → the header claims no duration. */
  durationMs?: number
  /** The turn ended in the error frame — header suffix ' — failed'. */
  failed?: boolean
  /** Stopped by the person — the transcript says so even when no step had run. */
  stopped?: boolean
  /** The runtime dialect the turn ran on. 'codex' → hollow bullets, no
      chevrons, honesty footnote (status only, no per-step detail).
      'claude' → filled bullets + detail chevrons. Absent = UNKNOWN (e.g. the
      project-default model name hadn't resolved at send) → claim nothing:
      hollow bullets, no footnote; a chevron only where a detail frame
      actually arrived (direct evidence beats the stamp). */
  runtime?: string
}
