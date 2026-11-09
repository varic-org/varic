/** The run panel's numbers — NODE_OBSERVABILITY_PLAN "Phase 1", formats as written there.
 *  Pure: no React, no service layer. `formatCost` is chat's, shared on purpose: one dollar
 *  formatter, so a chat turn and a workflow step never disagree on rounding.
 */
import type { NodeMetrics, NodeRunRow, WorkflowRunDetail } from '../../../services/workflowTypes'
import { formatCost } from '../ChatTab/messages'

const pad = (n: number) => String(n).padStart(2, '0')

/** 317ms · 1.2s · 45s · 1m 02s · 1h 04m */
export function fmtDuration(ms: number): string {
  if (ms < 1000) return `${Math.round(ms)}ms`
  const s = ms / 1000
  if (s < 10) return `${(Math.floor(s * 10) / 10).toFixed(1)}s`
  if (s < 60) return `${Math.floor(s)}s`
  const m = Math.floor(s / 60)
  if (m < 60) return `${m}m ${pad(Math.floor(s % 60))}s`
  return `${Math.floor(m / 60)}h ${pad(m % 60)}m`
}

/** 842 · 12.4k · 1.2M */
export function fmtTokens(n: number): string {
  if (n < 1000) return String(n)
  if (n < 1_000_000) return `${(n / 1000).toFixed(1)}k`
  return `${(n / 1_000_000).toFixed(1)}M`
}

/** `est. $0.184` on cloud; `≈$0.184 notional` on desktop (decision 7: inline, never a
 *  tooltip — a subscription turn shown as plain dollars reads as a bill). `—` when unpriced. */
export function fmtCost(usd: number | null | undefined, opts?: { notional?: boolean }): string {
  if (usd == null) return '—'
  const s = formatCost(usd)
  return opts?.notional ? `≈${s} notional` : `est. ${s}`
}

/** input + cache_read + cache_write + output. A null term makes the whole figure null:
 *  prompt caching puts the real prompt in `cache_read`, so a sum with a missing term is not
 *  "roughly right", it is the confident under-count PR-1 §9 refused to write. */
export function headlineTokens(m: NodeMetrics): number | null {
  // Null ONLY when the model's own two counts are missing. A null cache count is not
  // "unreported": on desktop the cache write is folded into `input_tokens` and never
  // split out, and the pricing seam already treats a missing cache count as 0 — the
  // headline follows the same rule, or every desktop row would read `— tok` forever.
  if (m.input_tokens == null || m.output_tokens == null) return null
  return m.input_tokens + (m.cache_read ?? 0) + (m.cache_write ?? 0) + m.output_tokens
}

/** Share of the headline served from cache; null when the headline is unknown or zero. */
export function cachedShare(m: NodeMetrics): number | null {
  const total = headlineTokens(m)
  if (!total || m.cache_read == null) return null
  return m.cache_read / total
}

export const CACHED_SHARE_MIN = 0.1

/** `13.5k tok`, or with `withCached` `13.5k tok (11.9k cached)` — the suffix only once cache is ≥ 10 % of the headline. */
export function tokensLabel(m: NodeMetrics, withCached = false): string {
  // The cached suffix is the dock header's (Phase 2); the 380px panel row carries the
  // headline only and keeps the breakdown in its tooltip — as the approved mock draws it.
  const total = headlineTokens(m)
  if (total == null) return '— tok'
  const share = cachedShare(m)
  const cached =
    withCached && share != null && share >= CACHED_SHARE_MIN ? ` (${fmtTokens(m.cache_read!)} cached)` : ''
  return `${fmtTokens(total)} tok${cached}`
}

/** The tooltip breakdown; null when any count is missing (a partial breakdown would imply
 *  the missing one is zero). */
export function tokensTip(m: NodeMetrics): string | null {
  if (m.input_tokens == null || m.cache_read == null || m.output_tokens == null) return null
  return `in ${fmtTokens(m.input_tokens)} · cache ${fmtTokens(m.cache_read)} · out ${fmtTokens(m.output_tokens)}`
}

export function passesLabel(m: NodeMetrics): string {
  return m.passes === 1 ? '1 pass' : `${m.passes} passes`
}

export function isRetried(nr: Pick<NodeRunRow, 'metrics'>): boolean {
  return (nr.metrics?.passes ?? 0) > 1
}

/** One token of the numbers line, joined to the previous by `sep` (` · ` unless said
 *  otherwise; `\n` breaks the line). `tone` colours it; `tip` hangs a tooltip; `href`
 *  makes it a link. */
export type NumberSegment = { text: string; tone?: 'warning'; tip?: string; href?: string; sep?: string }

const TYPE_WORD: Record<string, string> = { launch_run: 'launch' }
// Steps that never call a model: "no model calls" on a trigger is noise, not information.
const NEVER_MODEL = new Set(['trigger', 'gate', 'launch_run', 'await_tickets'])
// Steps that ALWAYS call a model. For these a null `metrics` can only mean the call was not
// metered — a run recorded before the capture shipped, or a stub — never that no call was
// made. "no model calls" on run 28's Investigate step would be a false sentence.
const MODEL_STEP = new Set(['agent', 'llm', 'classify'])

/** `agent · 1m 02s · 1 pass · 9 calls · 13.5k tok · est. $0.184` — or `action · 317ms ·
 *  no model calls`. `metrics` absent (a plane that predates the field) says nothing; only an
 *  explicit null on a finished step is "no model calls". `withCached` adds the cached suffix
 *  to the tokens figure — the dock header's, never the 380 px row's (PR-3 §4). */
export function rowNumbers(
  nr: Pick<NodeRunRow, 'node_type' | 'status' | 'latency_ms' | 'metrics'>,
  opts?: { withCached?: boolean },
): NumberSegment[] {
  const out: NumberSegment[] = [{ text: TYPE_WORD[nr.node_type] ?? nr.node_type }]
  if (nr.latency_ms != null) out.push({ text: fmtDuration(nr.latency_ms) })
  const m = nr.metrics
  if (m) {
    out.push({ text: passesLabel(m), tone: m.passes > 1 ? 'warning' : undefined })
    out.push({ text: `${m.calls} call${m.calls === 1 ? '' : 's'}` })
    out.push({ text: tokensLabel(m, opts?.withCached), tip: tokensTip(m) ?? undefined })
    out.push({ text: fmtCost(m.cost_usd, { notional: m.notional }) })
  } else if (m === null && !NEVER_MODEL.has(nr.node_type) && (nr.status === 'done' || nr.status === 'failed')) {
    out.push({ text: MODEL_STEP.has(nr.node_type) ? 'not metered' : 'no model calls' })
  }
  return out
}

type RunSlice = Pick<WorkflowRunDetail, 'node_runs' | 'started_at' | 'completed_at' | 'cost_usd' | 'coding' | 'coding_cost_usd'>

const metricsOf = (run: Pick<WorkflowRunDetail, 'node_runs'>) => run.node_runs.filter(nr => nr.metrics).map(nr => nr.metrics!)

/** Desktop spent a subscription: every metered step says so. With no metered step the plane
 *  is unknown and the figure is shown as billed. */
const isNotional = (run: Pick<WorkflowRunDetail, 'node_runs'>) => {
  const m = metricsOf(run)
  return m.length > 0 && m.every(x => x.notional)
}

/** `github.com/o/checkout-sim/pull/2` → `checkout-sim#2`; anything else drops the scheme. */
export function prLabel(url: string): string {
  const m = /\/([^/]+)\/pull\/(\d+)/.exec(url)
  return m ? `${m[1]}#${m[2]}` : url.replace(/^https?:\/\//, '')
}

/** The ticket a launch step points at. TWO places hold it and both are load-bearing:
 *  the resume writes `outputs.ticket_id` when the coding run finishes, but while the step
 *  is PARKED — which is the whole time anyone is watching — outputs is only the park's
 *  `{proposals: [...]}` and the id lives on the proposal's params. Reading one of the two
 *  is how the pointer came to say "ticket —" for the entire life of a run. Null on any
 *  shape that does not carry a string id: this feeds render paths, it never throws. */
export function ticketIdOf(nr: Pick<NodeRunRow, 'outputs'>): string | null {
  const out = nr.outputs as { ticket_id?: unknown; proposals?: unknown } | undefined
  if (typeof out?.ticket_id === 'string' && out.ticket_id) return out.ticket_id
  if (typeof out?.ticket_id === 'number') return String(out.ticket_id)
  const first = Array.isArray(out?.proposals) ? out.proposals[0] : undefined
  const id = (first as { params?: { ticket_id?: unknown } } | null | undefined)?.params?.ticket_id
  return typeof id === 'string' && id ? id : null
}

/** The launch row's second line: `ticket WF-31-1 · est. $1.24 · PR checkout-sim#2 ↗`. The
 *  key falls back to `#<id>`; the cost is `—` until the runner has priced the ticket; a
 *  plane that predates `coding` shows the id alone and claims no figure. Null on any other
 *  step. There is no ticket route in this app, so the key is text, not a link. */
export function ticketLine(
  nr: Pick<NodeRunRow, 'node_type' | 'outputs'>,
  run: Pick<WorkflowRunDetail, 'node_runs' | 'coding'>,
): NumberSegment[] | null {
  const id = nr.node_type === 'launch_run' ? ticketIdOf(nr) : null
  if (id == null) return null
  const entry = run.coding?.find(c => c.ticket_id === id)
  if (!entry) return [{ text: `ticket ${id}` }]
  const out: NumberSegment[] = [
    { text: `ticket ${entry.key ?? `#${entry.ticket_id}`}` },
    { text: fmtCost(entry.cost_usd, { notional: isNotional(run) }) },
  ]
  if (entry.pr_url) out.push({ text: `PR ${prLabel(entry.pr_url)} ↗`, href: entry.pr_url })
  return out
}

/** The header's second line: `1m 04s · 1 model pass · 9 calls · 12.4k tok · est. $0.184`,
 *  then on its own line `+ est. $1.24 coding ↗` once every launched ticket is priced.
 *  Wall time is the run's own clock (waves run steps in parallel, so summed latencies lie);
 *  a live run measures to `now`. Cost is the run row's `cost_usd` verbatim — the server
 *  already nulls it when any step is unpriced, and a launched ticket's spend is not in it:
 *  the coding figure is a separate segment, never added (decision 4), and breaks the line
 *  because `$0.184 + $1.24` on one line reads as a sum. */
export function runNumbers(run: RunSlice, now = Date.now()): NumberSegment[] {
  const out: NumberSegment[] = []
  const t0 = run.started_at ? Date.parse(run.started_at) : NaN
  const t1 = run.completed_at ? Date.parse(run.completed_at) : now
  if (!Number.isNaN(t0) && !Number.isNaN(t1) && t1 >= t0) out.push({ text: fmtDuration(t1 - t0) })
  const metered = metricsOf(run)
  if (metered.length === 0) {
    if (run.node_runs.some(nr => nr.metrics === null && MODEL_STEP.has(nr.node_type))) out.push({ text: 'not metered' })
    else if (run.node_runs.some(nr => nr.metrics === null)) out.push({ text: 'no model calls' })
  } else {
    const passes = metered.reduce((a, m) => a + m.passes, 0)
    const calls = metered.reduce((a, m) => a + m.calls, 0)
    const heads = metered.map(headlineTokens)
    const tokens = heads.some(h => h == null) ? null : heads.reduce((a, h) => a! + h!, 0)
    out.push({ text: `${passes} model pass${passes === 1 ? '' : 'es'}` })
    out.push({ text: `${calls} call${calls === 1 ? '' : 's'}` })
    out.push({ text: tokens == null ? '— tok' : `${fmtTokens(tokens)} tok` })
    out.push({ text: run.cost_usd == null ? 'cost —' : fmtCost(run.cost_usd, { notional: isNotional(run) }) })
  }
  if (run.coding_cost_usd != null) {
    const prs = (run.coding ?? []).filter(c => c.pr_url)
    const href = prs.length === 1 ? prs[0].pr_url : undefined
    out.push({
      sep: '\n',
      text: `+ ${fmtCost(run.coding_cost_usd, { notional: isNotional(run) })} coding${href ? ' ↗' : ''}`,
      tip: "the coding ticket's own spend — kept separate, never summed",
      href,
    })
  }
  return out
}
