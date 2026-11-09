import type { Message, TraceEvent, TraceStep, TurnTraceData } from './types'

// ─── Trace weaving (chat trace redesign, 2026-08-15) ─────────────────────────
// Pure functions the parent's stream callbacks drive. The wire contract:
//   {status}                    — a plain start line (local verb form, codex,
//                                 cloud, or an old server) → a new running step
//   {status, detail?, kind:'result'}   — resolves the most recent running step
//   {status, detail, kind:'thinking'}  — a resolved thinking step (counted)
//   {status, kind:'cap'}               — the structured step-limit notice
//   {delta}                     — one round's narration text
// The tool loop is sequential, so at most ONE step is genuinely running; a new
// frame of any other type implies the previous running step finished.

// Pure-liveness statuses: shown live under the newest row while streaming but
// never retained and never counted. Source of truth:
// services/orchestrator/chat.py::_tool_status_text — its 'thinking' branch emits
// this before the resolved 'Thought for Ns' step (which IS counted). The cloud
// twin (services/backend/devtools/api/__init__.py::_tool_status_text) has no liveness branch.
export const LIVENESS_STATUSES: readonly string[] = ['Thinking…']
export const isLivenessStatus = (s: string) => LIVENESS_STATUSES.includes(s)

export interface StatusMeta {
  detail?: string
  kind?: string
  /** Result frames only: the bare tool name that produced the result — the
      pairing hint, so a result resolves ITS start row even if tool calls ever
      run out of order (the SDK dispatches control requests as separate tasks;
      today's CLI is serial, but pairing must not depend on that). */
  tool?: string
}

// The start-line label each local tool's pre-call status opens with
// (chat.py::_tool_status_text — our own strings, matched literally). Used only
// to pair a result frame carrying a `tool` hint with its start row.
//
// `get_diff` (Review) is DELIBERATELY ABSENT. Its two start lines are "Reading this
// stream's changes..." and "Reading the changes to <path>...", whose only shared prefix is
// read_file's own "Reading " — so a hint here would pair a get_diff result with whatever
// file the model happened to open last. The no-hint fallback (the most recent RUNNING
// step) is correct for a serial tool loop and is what a review turn already gets; a wrong
// hint would be strictly worse than none. Nothing else in the client reads tool names:
// every trace label is the server's own `status` string, rendered verbatim.
const TOOL_START_PREFIXES: Record<string, string> = {
  read_file: 'Reading ',
  grep_code: 'Searching',
  edit_file: 'Editing ',
}

function lastRunningIdx(events: TraceEvent[]): number {
  for (let i = events.length - 1; i >= 0; i--) {
    const e = events[i]
    if (e.t === 'step' && e.state === 'running') return i
  }
  return -1
}

/** The step a result frame resolves. With a `tool` hint: the most recent
    UNRESOLVED step (running, or start-settled with no result yet) whose start
    label names that tool — searched back only to the current round's narration
    boundary, so a stale row from an earlier round can never swallow a fresh
    result. Without a hint, or with no match: the most recent running step
    (the serial-loop behavior). */
function resultTargetIdx(events: TraceEvent[], tool?: string): number {
  const prefix = tool ? TOOL_START_PREFIXES[tool] : undefined
  if (prefix) {
    for (let i = events.length - 1; i >= 0; i--) {
      const e = events[i]
      if (e.t === 'narration') break
      if (e.t === 'step' && e.resolvedLabel === undefined && e.kind !== 'thinking'
          && (e.state === 'running' || e.state === 'done')
          && e.label.startsWith(prefix)) return i
    }
  }
  return lastRunningIdx(events)
}

/** Close the running step (if any): 'done' on ordinary progress, 'failed' when
    the turn errored under it (danger ×, '— didn’t finish'), 'stopped' when the
    user pressed Stop (muted, '— stopped' — stopping isn't failure). */
export function settleRunning(events: TraceEvent[], state: 'done' | 'failed' | 'stopped' = 'done'): TraceEvent[] {
  const idx = lastRunningIdx(events)
  if (idx === -1) return events
  const next = [...events]
  next[idx] = { ...(next[idx] as TraceStep), state }
  return next
}

/** Weave one status frame into the trace. Liveness statuses are the CALLER's
    business (filtered before this — they are never retained). */
export function weaveStatus(events: TraceEvent[], status: string, meta?: StatusMeta): TraceEvent[] {
  const kind = meta?.kind
  if (kind === 'result') {
    const idx = resultTargetIdx(events, meta?.tool)
    if (idx !== -1) {
      const step = events[idx] as TraceStep
      const next = [...events]
      next[idx] = { ...step, resolvedLabel: status, detail: meta?.detail, kind: 'result', state: 'done' }
      return next
    }
    // Orphan result (no start frame reached this client) — still a real,
    // finished step; render it resolved rather than dropping the fact.
    return [...events, { t: 'step', label: status, detail: meta?.detail, kind: 'result', state: 'done' }]
  }
  if (kind === 'thinking') {
    return [...settleRunning(events), { t: 'step', label: status, detail: meta?.detail, kind: 'thinking', state: 'done' }]
  }
  if (kind === 'cap') {
    return [...settleRunning(events), { t: 'cap', text: status }]
  }
  // Plain start line: previous running step is implicitly finished.
  return [...settleRunning(events), { t: 'step', label: status, state: 'running' }]
}

/** Weave one delta into the trace.

    LOCAL plane (`roundDeltas` true): deltas are ROUND-level and the wire piece
    carries the '\n\n' separator on non-first rounds — a separator-prefixed
    piece starts a new narration event (strip exactly the separator, so
    narrations.join('\n\n') rebuilds the persisted text byte-for-byte — what
    splitForRender checks against).

    CLOUD plane (`roundDeltas` false): the twin re-CHUNKS one final answer into
    arbitrary fragments (no round contract on that wire), so every piece
    coalesces into a single growing narration — never split on a '\n\n' that is
    just a paragraph break landing on a chunk boundary. */
export function weaveNarration(events: TraceEvent[], piece: string, roundDeltas: boolean): TraceEvent[] {
  const last = events[events.length - 1]
  if (!roundDeltas && last && last.t === 'narration') {
    return [...events.slice(0, -1), { t: 'narration', text: last.text + piece }]
  }
  // A separator only follows an earlier round. A FIRST round that opens on blank lines
  // (Qwen3.6 writes '\n\n' after its thinking) is the model's own text: stripping it broke
  // the byte-exact rebuild, and splitForRender then drew the answer twice.
  const separated = roundDeltas && piece.startsWith('\n\n') && events.some(e => e.t === 'narration')
  const text = separated ? piece.slice(2) : piece
  return [...settleRunning(events), { t: 'narration', text }]
}

export function traceStepCount(events: TraceEvent[]): number {
  return events.reduce((n, e) => (e.t === 'step' ? n + 1 : n), 0)
}

/** Attach the buffer's woven trace to the message that owns the finished turn.
    MERGE, never clobber (a done frame racing a Stop must not lose the
    stop-attached events), and only onto the expected role — same discipline as
    v1's activity attach, which was adversarially verified. */
export function attachTrace(
  msg: Message,
  events: TraceEvent[],
  opts: { startedAt: number | null; runtime?: string; failed?: boolean; stopped?: boolean },
): Message {
  const settled = settleRunning(events, opts.failed ? 'failed' : opts.stopped ? 'stopped' : 'done')
  const prev = msg.trace
  const merged: TurnTraceData = {
    events: [...(prev?.events ?? []), ...settled],
    durationMs: opts.startedAt != null ? Date.now() - opts.startedAt : prev?.durationMs,
    failed: opts.failed || prev?.failed || undefined,
    stopped: opts.stopped || prev?.stopped || undefined,
    runtime: opts.runtime ?? prev?.runtime,
  }
  return { ...msg, trace: merged }
}

/** Render-time split of a finished turn: the final round belongs in the bubble,
    earlier rounds render as narration blocks inside the trace. Derived, never a
    content mutation — the persisted text stays whole (copy/scrollback/reload
    agree).

    ZERO-JITTER CONTRACT: the done moment may move nothing
    the user is reading. A clean promotion only ever removes the LAST rendered
    block (the final narration — nothing above it shifts, and the bubble appears
    below where it stood). When the split can't promote cleanly — narrations
    don't rebuild the content byte-exactly, or step events trail the last
    narration (turn ended on a tool call) — the trace KEEPS its narration blocks
    in place and the bubble carries the full text: a rare, bounded duplication
    (3-line clamp) is the price; yanking blocks out of the middle of what the
    user is reading was the exact complaint. */
export function splitForRender(content: string, trace: TurnTraceData): { bubble: string; events: TraceEvent[] } {
  const events = trace.events
  if (traceStepCount(events) === 0) return { bubble: content, events: [] }
  const narrIdx: number[] = []
  events.forEach((e, i) => { if (e.t === 'narration') narrIdx.push(i) })
  if (narrIdx.length === 0) return { bubble: content, events }
  const joined = narrIdx.map(i => (events[i] as { text: string }).text).join('\n\n')
  const last = narrIdx[narrIdx.length - 1]
  if (joined !== content || events.slice(last + 1).some(e => e.t === 'step')) {
    return { bubble: content, events }
  }
  return {
    bubble: (events[last] as { text: string }).text,
    events: [...events.slice(0, last), ...events.slice(last + 1)],
  }
}
