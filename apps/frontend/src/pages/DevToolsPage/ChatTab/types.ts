import React from 'react'
import type { ChatContext, ChatScope, ConversationSummary, OutgoingAttachment, AttachmentOut } from '../../../services/devtoolsService'
import type { SourcesUsed } from './sourcesConsulted'
import type { TurnFile } from './turnFiles'

// ─── Lifted chat buffer (owned by DevToolsPage) ───────────────────────────────
// An in-flight turn's state, held above ChatTab so a reply keeps streaming while the tab
// is away. One buffer per conversation.

export interface StreamBuffer {
  scope: string                  // the project or workspace it belongs to (`scopeKey`) — a switch never re-binds another's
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
  abortController: AbortController | null
  // Explicit New Chat dismisses a finished/idle buffer so remount re-bind won't re-adopt it.
  // A buffer still loading wins regardless of this flag.
  dismissed?: boolean
}

// Args ChatTab hands up when it kicks off a chat turn. The parent owns the
// AbortController + delta callbacks; ChatTab only supplies the request payload +
// the optimistic bubbles to seed the buffer.
export interface StartChatArgs {
  message: string
  model: string
  /** Reasoning effort for this send (FB-19 round 2). undefined = unarmed — the
      request carries no effort field at all (the honest contract). */
  effort?: string
  /** Extended-thinking toggle (2026-08-10). undefined = unarmed — no field on
      the wire; true only when the sent model has the 'thinking-toggle'
      capability (same honest contract as effort). */
  thinking?: boolean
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
  /** A failed first turn may still have made its conversation. May answer, later, a truer
   *  sentence for the failed turn's card than the one the server sent. */
  onError?: (said: string) => void | Promise<string>
}

// ─── Mic props (state owned by DevToolsPage) ──────────────────────────────────

export interface MicProps {
  /** null = a workspace chat, about no project (the workspace AI Chat). */
  projectId: number | null
  /** Where this chat's conversations live: the project, else the workspace. */
  scope: ChatScope
  /** The workspace sharing and copying go through; null until it is known. */
  workspaceId: number | null
  isLocal: boolean           // F12: attachments are local-only in v1 — hide the control in a team workspace
  isRecording: boolean
  micError: string | null
  setMicError: (err: string | null) => void
  isTranscribing: boolean
  committedTextRef: React.MutableRefObject<string>
  handleToggleRecording: (currentInput: string) => void
  chatSetInputRef: React.MutableRefObject<((text: string) => void) | null>
  // The Integrations page. DevToolsPage owns `selectCapability`, so the Sources picker's
  // "nothing connected yet" door is a callback handed down rather than a URL pushed from
  // inside the composer — the shape every other pane's onOpenIntegrations already has.
  onOpenIntegrations: () => void
  // Set while the project's box is offline: the strip above the transcript, and its fix.
  boxOffline?: { onChangeBox: () => void } | null
  // Lifts the active conversation key (real id, or a provisional 'new:*' key while a
  // brand-new conversation's first turn is in flight) up to DevToolsPage.
  onActiveConversationChange?: (convKey: string | null) => void
  // ── Lifted stream buffer (owned by DevToolsPage) ──
  // convKey is the conversationId, or a provisional key for a brand-new conversation
  // (the server only returns the real id in the done frame; the parent re-keys then).
  getBuffer: (convKey: string) => StreamBuffer | undefined
  // Remount re-bind: the key of this chat's live buffer, so a remounted ChatTab re-adopts
  // the in-flight conversation. null = none.
  findActiveBufferKey: () => string | null
  // Force a re-render after mutating a parent-owned buffer in place.
  // Explicit New Chat: this chat's finished/idle buffers are no longer re-adopted on remount.
  dismissBuffer: () => void
  startChatStream: (convKey: string, args: StartChatArgs) => void
  stopChatStream: (convKey: string) => void
  // ── Conversation list, owned by DevToolsPage ──
  // ChatTab reads it, mutates via onConversationsChange, and asks for a server refresh
  // via refreshConversations.
  conversations: ConversationSummary[]
  /** Whose chats `conversations` holds; null until a list has landed. */
  conversationsFor: ChatScope | null
  /** This scope's list is still being fetched: skeletons, never an empty-list message. */
  conversationsLoading: boolean
  onConversationsChange: (updated: ConversationSummary[]) => void
  refreshConversations: () => void
  onPinConversation: (id: string) => void
  // Open a specific conversation. Consumed once — ChatTab loads it then calls
  // onOpenConversationConsumed.
  openConversationId?: string | null
  onOpenConversationConsumed?: () => void
  // Bumped by a New-chat request.
  newChatToken?: number
  // The parent's New-chat request (it bumps the token above). The sidebar's own button
  // goes through it so the entry seed sees the claim and does not re-open a chat.
  onNewChat?: () => void
  // A brand-new conversation's buffer was re-keyed provisional → real id in the parent.
  // A ChatTab that adopted the provisional key re-binds to the real id here.
  lastRekey?: { from: string; to: string } | null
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
  role: 'user' | 'assistant' | 'system' | 'error' | 'success' | 'warning' | 'compact'
  content: string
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
  tokens_input?: number | null
  tokens_output?: number | null
  cost_usd?: string | number | null
  model_used?: string | null
  // F12: attachments on a user bubble. url is the server serve-route for persisted
  // messages, or a local object-URL for the optimistic just-sent message.
  attachments?: AttachmentOut[]
  // WHAT THIS ANSWER CONSULTED (R410). Set from the done frame while live, and re-read on
  // reload from the message's own row (`toClientMessage`): an account that vanishes on
  // refresh is an account nobody can check. Unlike `trace` this is NOT live-only; `trace` is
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
  /** A teammate reading a shared chat may not use these connections, which this answer used:
   *  its body is blank and only a sentence stands in its place. */
  hidden_by?: string[]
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
