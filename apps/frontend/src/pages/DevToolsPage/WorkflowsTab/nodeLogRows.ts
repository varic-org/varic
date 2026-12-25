/** The dock's rows and words — NODE_OBSERVABILITY_PLAN "Phase 2", the mock is exact.
 *  Pure: no React, no service layer. One trace event becomes one row here; the JSX in
 *  NodeLogRow.tsx / NodeLogHeader.tsx renders the result generically, so the strings the
 *  dock shows are the strings this file is tested on.
 */
import type { NodeMetrics, NodeRunRow, TraceEvent } from '../../../services/workflowTypes'
import { modelIdLabel } from '../../../components/ModelPicker/gateway'
import { notReachedLines, type ReasonLine } from './sourceReasons'
import { hiddenSentence, isHidden } from '../../../utils/connectionAccess'
import { fmtCost, rowNumbers, tokensLabel, type NumberSegment } from './nodeLogFormat'

export type LogTone = 'danger' | 'warning' | 'strong'
/** `[+62.0s | kind | message | end]` — the four columns of one row. */
export interface LogRow {
  key: string; t: string; kind: string; message: string; end: string; tone?: LogTone
  /** The `sources` row's `N not reached`, one sentence each — `end` expands to show them. */
  reasons?: ReasonLine[]
}
/** A centred hairline between passes: `pass 2 of 2`. */
export interface PassLine { key: string; pass: string }
export type LogLine = LogRow | PassLine

/** `+62.0s`; `+—` when the run predates `t` — never a made-up zero. */
export function fmtT(t: number | undefined): string {
  return typeof t === 'number' ? `+${t.toFixed(1)}s` : '+—'
}

const str = (v: unknown) => (typeof v === 'string' ? v : '')
const num = (v: unknown) => (typeof v === 'number' ? v : null)
const list = (v: unknown) => (Array.isArray(v) ? v : [])
const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? '' : 's'}`

/** One event → one row. `last`+`live` decide whether a trailing shape miss says "retrying":
 *  a trace that ENDS on a miss with the step over means nothing retried. */
export function shapeEvent(ev: TraceEvent, opts?: { last?: boolean; live?: boolean }): LogRow {
  const t = fmtT(ev.t)
  const base = { key: '', t, end: '' }
  switch (ev.kind) {
    case 'tool': {
      // A SOURCE call names its source as the kind and the tool as the message, so a row
      // reads `sentry · search_issues {"query":…}` — the report R327 promises, per call.
      const source = str(ev.source)
      const kind = source || (ev.tool === 'read_file' ? 'read' : str(ev.tool) || 'tool')
      const path = source ? [str(ev.tool), str(ev.args)].filter(Boolean).join(' ') : str(ev.path)
      if (ev.error != null) {
        return { ...base, kind, message: path ? `${path}  ! ${str(ev.error)}` : `! ${str(ev.error)}`, tone: 'danger' }
      }
      const chars = num(ev.chars)
      return { ...base, kind, message: path, end: chars == null ? '' : `${chars.toLocaleString('en-US')} chars` }
    }
    case 'sources_capped': {
      // `{ceiling: 'calls', calls, cap}` or `{ceiling: 'minutes', seconds, cap}` from the
      // owned runtime; the connector's older event carried only `note` and its report.
      const ceiling = str(ev.ceiling)
      const spent = ceiling === 'minutes' ? `${num(ev.seconds) ?? 0}s/${num(ev.cap) ?? 0} min` : `${num(ev.calls) ?? 0}/${num(ev.cap) ?? 0} calls`
      return { ...base, kind: 'sources', message: ceiling ? `capped · ${ceiling} · ${spent}` : `capped · ${str(ev.note)}`, tone: 'warning' }
    }
    case 'sources_unreachable':
      return { ...base, kind: 'sources', message: `lost · ${list(ev.names).map(String).join(', ')} — ${str(ev.note)}`, tone: 'danger' }
    case 'tools_capped':
      return { ...base, kind: 'tools', message: `capped · ${num(ev.ran) ?? 0}/${num(ev.cap) ?? 0}`, tone: 'warning' }
    case 'tools_withdrawn':
      return { ...base, kind: 'tools', message: `withdrawn · ${list(ev.tools).map(String).join(', ')} — ${str(ev.note)}`, tone: 'warning' }
    case 'sources': {
      const used = list(ev.used).map(String)
      const reasons = notReachedLines(ev.not_reached)
      const missed = list(ev.not_reached).length
      return {
        ...base, kind: 'sources', message: used.length ? used.join(' · ') : 'none',
        end: missed ? `${missed} not reached` : '', ...(reasons.length ? { reasons } : {}),
      }
    }
    case 'tools_target':
      return { ...base, kind: 'tools', message: `${list(ev.tools).map(String).join(', ')} → ${str(ev.repo)}` }
    case 'sources_used':
      return { ...base, kind: 'sources', message: `${plural(num(ev.calls) ?? 0, 'call')} · ${num(ev.seconds) ?? 0}s`, tone: 'strong' }
    case 'shape_miss': {
      const retrying = !(opts?.last && !opts?.live)
      return { ...base, kind: 'shape', message: `${str(ev.why)}${retrying ? ' — retrying' : ''}`, tone: 'warning' }
    }
    case 'agent': {
      if (ev.stub) return { ...base, kind: 'agent', message: `stub · ${str(ev.error) || str(ev.note)}`, tone: 'danger' }
      const attempts = num(ev.attempts)
      const parts = [modelIdLabel(str(ev.model)), ev.shaped ? 'shaped' : '', attempts == null ? '' : plural(attempts, 'attempt')].filter(Boolean)
      return { ...base, kind: 'agent', message: parts.join(' · ') }
    }
    case 'confidence_capped':
      return { ...base, kind: 'conf', message: `capped · ${str(ev.note)}`, tone: 'warning' }
    case 'metrics': {
      const m = ev as unknown as NodeMetrics
      return {
        ...base, kind: 'pass', tone: 'strong',
        message: `${plural(m.turns ?? 0, 'turn')} · ${tokensLabel(m, true)} · ${fmtCost(m.cost_usd, { notional: m.notional })}`,
      }
    }
    default: {
      const { kind, t: _t, ...rest } = ev
      const payload = Object.keys(rest).length ? ` ${JSON.stringify(rest)}` : ''
      return { ...base, kind: 'other', message: `${kind}${payload}` }
    }
  }
}

/** What follows a pass's `metrics` but still belongs to that pass: its verdict, not new work. */
const TRAILING = new Set(['shape_miss', 'agent', 'confidence_capped'])

/** Every event as a row, in order, with a `pass K of N` line before each pass after the
 *  first. A pass starts at the first non-trailing event after a `metrics` event; N counts
 *  the metrics events plus one for a pass that has started and not yet reported. */
export function logLines(all: TraceEvent[], opts: { live: boolean }): LogLine[] {
  // Which connections a step dialled is bookkeeping for who may see it, not a step of work.
  const events = all.filter(e => e.kind !== 'sources_dialled')
  const starts: number[] = []
  events.forEach((ev, i) => {
    if (ev.kind !== 'metrics') return
    const j = events.findIndex((e, k) => k > i && !TRAILING.has(e.kind))
    if (j !== -1) starts.push(j)
  })
  const passes = events.filter(e => e.kind === 'metrics').length + (starts.length && starts[starts.length - 1] > lastMetrics(events) ? 1 : 0)
  const out: LogLine[] = []
  events.forEach((ev, i) => {
    const k = starts.indexOf(i)
    if (k !== -1) out.push({ key: `pass-${i}`, pass: `pass ${k + 2} of ${passes}` })
    out.push({ ...shapeEvent(ev, { last: i === events.length - 1, live: opts.live }), key: `e-${i}` })
  })
  return out
}

function lastMetrics(events: TraceEvent[]): number {
  for (let i = events.length - 1; i >= 0; i--) if (events[i].kind === 'metrics') return i
  return -1
}

/** Labels of the steps whose edges feed `nodeId` — what a pending step waits on. */
export function waitsOn(nodeId: string, edges: { source: string; target: string }[], labelOf: (id: string) => string): string[] {
  return edges.filter(e => e.target === nodeId).map(e => labelOf(e.source))
}

type Row = Pick<NodeRunRow, 'node_type' | 'status' | 'metrics' | 'outputs' | 'hidden_by'>

/** The engine's own sentence for a skipped step (`outputs.not_reached`): which check ended its path. */
const notReached = (nr: Pick<NodeRunRow, 'outputs'>): string | null => {
  const why = (nr.outputs as { not_reached?: unknown } | undefined)?.not_reached
  return typeof why === 'string' && why ? why : null
}

/** A step the run's Stop found running (`outputs.stopped`): it began, and was not let finish. */
const stoppedMidStep = (nr: Pick<NodeRunRow, 'outputs'>): boolean =>
  (nr.outputs as { stopped?: unknown } | undefined)?.stopped === true

/** Why the dock has no rows — null when it should show rows (or, live, wait for them). A
 *  step the engine has not reached has no row at all, which reads the same as `pending`. */
export function emptyState(nr: Row | undefined, events: TraceEvent[], waits: string[]): string | null {
  if (nr && isHidden(nr)) return hiddenSentence(nr.hidden_by!, 'step')
  if (!nr || nr.status === 'pending') return waits.length ? `Hasn't started — waiting on ${waits.join(', ')}.` : "Hasn't started."
  if (nr.status === 'skipped' && stoppedMidStep(nr)) return 'Stopped while it was running. It did not finish.'
  if (nr.status === 'skipped') return `Skipped — never ran. ${notReached(nr) ?? 'No step upstream reached it.'}`
  if (nr.node_type === 'trigger') return 'A trigger records the payload it received, in the run panel.'
  if (nr.node_type === 'gate') {
    if (nr.status === 'awaiting_approval') return 'Waiting for a decision — approve or reject it in the run panel.'
    const out = nr.outputs as { results?: { decision?: string }[]; posted_as?: string; posted_as_note?: string } | undefined
    let s = 'A gate records one thing: who decided, and when.'
    if (out?.posted_as) s += ` Decided as ${out.posted_as}`
    if (Array.isArray(out?.results)) {
      const ok = out.results.filter(r => r.decision === 'approved').length
      s += `${out.posted_as ? ' —' : ''} ${ok} approved, ${out.results.length - ok} rejected.`
    }
    if (out?.posted_as_note) s += ` ${out.posted_as_note}`
    return s
  }
  if (events.length > 0 || nr.status === 'running') return null
  if (nr.metrics === null) return 'This step calls no model. What it posted is in the run panel.'
  return 'No trace — recorded for runs after this shipped.'
}

/** The header's numbers: the row line without its type word (the header prints the type on
 *  its own), the cached suffix ON. */
export function headerNumbers(
  nr: Pick<NodeRunRow, 'node_type' | 'status' | 'latency_ms' | 'metrics' | 'outputs'> | undefined,
): NumberSegment[] {
  if (!nr || nr.status === 'pending') return [{ text: 'not started' }]
  if (nr.status === 'skipped' && stoppedMidStep(nr)) return [{ text: 'stopped' }]
  if (nr.status === 'skipped') return [{ text: 'skipped — not reached' }]
  return rowNumbers(nr, { withCached: true }).slice(1)
}
