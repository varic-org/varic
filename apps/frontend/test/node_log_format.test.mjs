// The run panel's numbers — NODE_OBSERVABILITY_PLAN "Phase 1", formats as written there.
//
// Every figure here is one that could not be got after the uat runs — which run cost how
// much. A wrong format is visible; a wrong RULE is not: a null cache count
// summed as zero prints a confident "20 tok" for a prompt that was mostly cache, and a run
// with one unpriced step summed as the priced ones prints a confident under-bill. Both are
// the lies PR-1 §4 and §9 removed on the wire; this file keeps the panel from re-adding them.
//
// `nodeLogFormat.ts` is a LEAF (no react) except for `formatCost`, which is shared with chat
// and lives in ChatTab/messages.ts. The import is pointed at the REAL one — compiled through
// the chat-family loader — so the 3-decimal branch under a dollar is tested where it lives.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { createRequire } from 'node:module'
import family from '../test-support/chat_family.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'node-log-format-'))

const familyUrl = pathToFileURL(join(here, '../test-support/chat_family.mjs')).href
writeFileSync(join(out, 'messages.mjs'), `import f from '${familyUrl}'\nexport const formatCost = f.formatCost\n`)
const src = readFileSync(join(here, '../src/pages/DevToolsPage/WorkflowsTab/nodeLogFormat.ts'), 'utf8')
assert.match(src, /from '\.\.\/ChatTab\/messages'/, 'nodeLogFormat.ts reuses chat formatCost — the one dollar formatter')
writeFileSync(join(out, 'nodeLogFormat.mjs'),
  transformSync(src.replace("'../ChatTab/messages'", "'./messages.mjs'"), { loader: 'ts', format: 'esm' }).code)
const F = await import(join(out, 'nodeLogFormat.mjs'))

const text = segs => segs.map((s, i) => (i === 0 ? '' : s.sep ?? ' · ') + s.text).join('')

/** A metrics row as PR-1 writes it: the mock's "investigate" step. */
const INVESTIGATE = {
  passes: 1, turns: 3, calls: 9,
  input_tokens: 500, cache_read: 11_900, cache_write: 0, output_tokens: 1_100,
  model: 'claude-opus-5-5', cost_usd: 0.184,
}
const node = (over = {}) => ({ node_type: 'agent', status: 'done', latency_ms: 62_000, metrics: INVESTIGATE, ...over })

// ─── time ──────────────────────────────────────────────────────────────────────
test('fmtDuration: the plan\'s four shapes, plus the mock\'s sub-10s decimal', () => {
  assert.equal(F.fmtDuration(317), '317ms')
  assert.equal(F.fmtDuration(1_200), '1.2s')
  assert.equal(F.fmtDuration(45_000), '45s')
  assert.equal(F.fmtDuration(62_000), '1m 02s')
  assert.equal(F.fmtDuration(3_840_000), '1h 04m')
  assert.equal(F.fmtDuration(0), '0ms')
})

// ─── tokens ────────────────────────────────────────────────────────────────────
test('fmtTokens: 842 / 12.4k / 1.2M', () => {
  assert.equal(F.fmtTokens(842), '842')
  assert.equal(F.fmtTokens(12_400), '12.4k')
  assert.equal(F.fmtTokens(1_200_000), '1.2M')
})

test('headlineTokens sums all four counts; a null term makes the headline null, never zero', () => {
  assert.equal(F.headlineTokens(INVESTIGATE), 13_500)
  // desktop: cache_write is null on the wire — the prompt was mostly cache and we cannot
  // say how much of it was written, so the headline is unknown, not "1.6k"
  // desktop: cache_write is folded into input_tokens and never split out — the headline still sums
  assert.equal(F.headlineTokens({ ...INVESTIGATE, cache_write: null }), 13_500)
  assert.equal(F.headlineTokens({ ...INVESTIGATE, input_tokens: null }), null)
})

test('cachedShare: cache_read over the headline; null when the headline is unknown or zero', () => {
  assert.ok(Math.abs(F.cachedShare(INVESTIGATE) - 11_900 / 13_500) < 1e-9)
  assert.ok(Math.abs(F.cachedShare({ ...INVESTIGATE, cache_write: null }) - 11_900 / 13_500) < 1e-9)
  assert.equal(F.cachedShare({ ...INVESTIGATE, cache_read: null }), null)
  assert.equal(F.cachedShare({ ...INVESTIGATE, input_tokens: 0, cache_read: 0, cache_write: 0, output_tokens: 0 }), null)
})

test('tokensLabel: the cached suffix appears at 10 % and not below it', () => {
  assert.equal(F.tokensLabel(INVESTIGATE), '13.5k tok')
  assert.equal(F.tokensLabel(INVESTIGATE, true), '13.5k tok (11.9k cached)')
  // exactly 10 %: 100 of 1000
  assert.equal(F.tokensLabel({ ...INVESTIGATE, input_tokens: 800, cache_read: 100, cache_write: 0, output_tokens: 100 }, true), '1.0k tok (100 cached)')
  // just under: 99 of 1000
  assert.equal(F.tokensLabel({ ...INVESTIGATE, input_tokens: 801, cache_read: 99, cache_write: 0, output_tokens: 100 }), '1.0k tok')
  assert.equal(F.tokensLabel({ ...INVESTIGATE, cache_write: null }, true), '13.5k tok (11.9k cached)')
  assert.equal(F.tokensLabel({ ...INVESTIGATE, input_tokens: null }), '— tok')
})

test('tokensTip: the breakdown the tooltip shows; null when any count is missing', () => {
  assert.equal(F.tokensTip(INVESTIGATE), 'in 500 · cache 11.9k · out 1.1k')
  assert.equal(F.tokensTip({ ...INVESTIGATE, output_tokens: null }), null)
})

// ─── cost ──────────────────────────────────────────────────────────────────────
test('fmtCost: three decimals under a dollar, two above, notional inline on desktop, — for null', () => {
  assert.equal(F.fmtCost(0.184), 'est. $0.184')
  assert.equal(F.fmtCost(1.24), 'est. $1.24')
  assert.equal(F.fmtCost(0.184, { notional: true }), '≈$0.184 notional')
  assert.equal(F.fmtCost(null), '—')
  assert.equal(F.fmtCost(undefined), '—')
})

test('formatCost (chat, shared): two decimals from a dollar, three from a cent, two significant digits below', () => {
  assert.equal(family.formatCost(1.24), '$1.24')
  assert.equal(family.formatCost(12), '$12.00')
  assert.equal(family.formatCost(0.184), '$0.184')
  assert.equal(family.formatCost(0), '$0.00')
  assert.equal(family.formatCost(0.0004), '$0.0004')
  // A gateway bills micro-costs: never floored to "< $0.001", never an exponent.
  assert.equal(family.formatCost(0.0014), '$0.0014')
  assert.equal(family.formatCost(0.00000315), '$0.0000032')
  assert.equal(family.formatCost('0.00000315'), '$0.0000032')
  assert.equal(family.formatCost(0.000927), '$0.00093')
  assert.equal(family.formatCost(0.0005), '$0.0005')
  assert.equal(family.formatCost(0.00999), '$0.01')
  assert.equal(family.formatCost(0.01), '$0.010')
  assert.equal(family.formatCost(null), '')
  assert.equal(family.formatCost('0.39'), '$0.390')
})

// ─── passes ────────────────────────────────────────────────────────────────────
test('passesLabel: 1 pass / 2 passes — never merged into one number', () => {
  assert.equal(F.passesLabel({ ...INVESTIGATE, passes: 1 }), '1 pass')
  assert.equal(F.passesLabel({ ...INVESTIGATE, passes: 2 }), '2 passes')
})

// ─── the row line (the mock's three scenarios) ─────────────────────────────────
test('row: a finished model step reads like the mock', () => {
  const segs = F.rowNumbers(node())
  assert.equal(text(segs), 'agent · 1m 02s · 1 pass · 9 calls · 13.5k tok · est. $0.184')
  assert.equal(segs.find(s => s.text === '1 pass').tone, undefined)
  assert.equal(segs.find(s => s.text.endsWith(' tok')).tip, 'in 500 · cache 11.9k · out 1.1k')
})

test('row: a retried step shows "2 passes" in warning and is flagged retried', () => {
  const nr = node({ status: 'failed', latency_ms: 121_000, metrics: { ...INVESTIGATE, passes: 2, calls: 17, cost_usd: 0.39 } })
  const segs = F.rowNumbers(nr)
  assert.equal(text(segs), 'agent · 2m 01s · 2 passes · 17 calls · 13.5k tok · est. $0.390')
  assert.equal(segs.find(s => s.text === '2 passes').tone, 'warning')
  assert.equal(F.isRetried(nr), true)
  assert.equal(F.isRetried(node()), false)
  assert.equal(F.isRetried(node({ metrics: null })), false)
})

test('row: a no-model step says so; a step that could never call a model does not', () => {
  assert.equal(text(F.rowNumbers(node({ node_type: 'action', latency_ms: 317, metrics: null }))), 'action · 317ms · no model calls')
  assert.equal(text(F.rowNumbers(node({ node_type: 'launch_run', latency_ms: 1_200, metrics: null }))), 'launch · 1.2s')
  assert.equal(text(F.rowNumbers(node({ node_type: 'trigger', latency_ms: 0, metrics: null }))), 'trigger · 0ms')
  assert.equal(text(F.rowNumbers(node({ node_type: 'gate', latency_ms: 1_020_000, metrics: null }))), 'gate · 17m 00s')
})

test('row: a step still running, or a plane that predates the field, claims nothing', () => {
  assert.equal(text(F.rowNumbers(node({ node_type: 'action', status: 'running', latency_ms: null, metrics: null }))), 'action')
  assert.equal(text(F.rowNumbers(node({ node_type: 'action', latency_ms: 317, metrics: undefined }))), 'action · 317ms')
  assert.equal(text(F.rowNumbers(node({ node_type: 'action', status: 'skipped', latency_ms: null, metrics: null }))), 'action')
})

test('row: a desktop step labels its cost notional from the event, not from the host', () => {
  const segs = F.rowNumbers(node({ metrics: { ...INVESTIGATE, notional: true } }))
  assert.equal(segs.at(-1).text, '≈$0.184 notional')
})

test('row: an unpriced model step reads "—" for cost, never $0', () => {
  const segs = F.rowNumbers(node({ metrics: { ...INVESTIGATE, cost_usd: null } }))
  assert.equal(segs.at(-1).text, '—')
})

// ─── the header roll-up ────────────────────────────────────────────────────────
const T0 = '2026-09-11T10:00:00Z'
const at = s => new Date(Date.parse(T0) + s * 1000).toISOString()
const run = (over = {}) => ({
  status: 'done', started_at: T0, completed_at: at(64), cost_usd: 0.184,
  node_runs: [
    node({ node_type: 'trigger', latency_ms: 0, metrics: null }),
    node(),
    node({ node_type: 'action', latency_ms: 317, metrics: null }),
    node({ node_type: 'launch_run', latency_ms: 1_200, metrics: null }),
  ],
  ...over,
})

test('header: the finished run rolls up like the mock', () => {
  assert.equal(text(F.runNumbers(run())), '1m 04s · 1 model pass · 9 calls · 13.5k tok · est. $0.184')
})

test('header: a retried run sums passes and calls across the steps', () => {
  const r = run({
    status: 'failed', completed_at: at(123), cost_usd: 0.39,
    node_runs: [node({ status: 'failed', latency_ms: 121_000, metrics: { ...INVESTIGATE, passes: 2, calls: 17, cost_usd: 0.39 } })],
  })
  assert.equal(text(F.runNumbers(r)), '2m 03s · 2 model passes · 17 calls · 13.5k tok · est. $0.390')
})

test('header: one unpriced step makes the run\'s cost "—", and one unknown headline makes tokens "—"', () => {
  const r = run({
    cost_usd: null,
    // the unknown headline is a model count the API did not report — not a folded cache count
    node_runs: [node(), node({ metrics: { ...INVESTIGATE, input_tokens: null, cost_usd: null } })],
  })
  assert.equal(text(F.runNumbers(r)), '1m 04s · 2 model passes · 18 calls · — tok · cost —')
})

test('header: a live run measures to now and shows what has accrued', () => {
  const r = run({ status: 'running', completed_at: null, cost_usd: null,
    node_runs: [node({ status: 'running', latency_ms: null, metrics: { ...INVESTIGATE, calls: 5, cost_usd: null,
      input_tokens: null, cache_read: null, cache_write: null, output_tokens: null } })] })
  assert.equal(text(F.runNumbers(r, Date.parse(T0) + 38_000)), '38s · 1 model pass · 5 calls · — tok · cost —')
})

test('a model step recorded before the capture is "not metered", never "no model calls"', () => {
  // run 28's Investigate step: a real Opus pass, a trace full of reads and source calls, and
  // `metrics: null` because nothing wrote usage yet. Only an action step made no call.
  assert.equal(text(F.rowNumbers(node({ node_type: 'agent', latency_ms: 62_000, metrics: null }))), 'agent · 1m 02s · not metered')
  assert.equal(text(F.rowNumbers(node({ node_type: 'action', latency_ms: 317, metrics: null }))), 'action · 317ms · no model calls')
  assert.equal(text(F.runNumbers(run({ cost_usd: null, node_runs: [node({ node_type: 'agent', metrics: null }), node({ node_type: 'action', latency_ms: 317, metrics: null })] }))),
    '1m 04s · not metered')
})

test('header: a run with no model step at all says so; a plane that predates metrics says nothing', () => {
  assert.equal(text(F.runNumbers(run({ cost_usd: null, node_runs: [node({ node_type: 'action', latency_ms: 317, metrics: null })] }))),
    '1m 04s · no model calls')
  assert.equal(text(F.runNumbers(run({ cost_usd: undefined, node_runs: [node({ node_type: 'action', latency_ms: 317, metrics: undefined })] }))),
    '1m 04s')
})

test('header: notional when every metered step is notional, and the ticket cost is never summed in', () => {
  const r = run({ node_runs: [node({ metrics: { ...INVESTIGATE, notional: true } })] })
  assert.equal(F.runNumbers(r).at(-1).text, '≈$0.184 notional')
  // the roll-up reads the run row's cost_usd verbatim — it has no ticket to add
  assert.equal(F.runNumbers(run({ cost_usd: 0.184 })).at(-1).text, 'est. $0.184')
})

// ─── the coding ticket: linked beside the model spend, never summed (decision 4) ──
const PR = 'https://github.com/o/checkout-sim/pull/2'
const TICKET = { ticket_id: 'WF-31-1', key: 'WF-31-1', cost_usd: 1.24, pr_url: PR }
const launch = (over = {}) => node({ node_type: 'launch_run', latency_ms: 1_200, metrics: null, outputs: { ticket_id: 'WF-31-1', pr_url: PR }, ...over })
const coded = (over = {}) => run({ coding: [TICKET], coding_cost_usd: 1.24, node_runs: [node(), launch()], ...over })

test('prLabel: repo#number off a GitHub PR url; anything else drops the scheme', () => {
  assert.equal(F.prLabel(PR), 'checkout-sim#2')
  assert.equal(F.prLabel('https://gitlab.example/o/r/-/merge_requests/7'), 'gitlab.example/o/r/-/merge_requests/7')
})

test('ticket line: the launch row reads like the mock, and its PR segment is the link', () => {
  const segs = F.ticketLine(launch(), coded())
  assert.equal(text(segs), 'ticket WF-31-1 · est. $1.24 · PR checkout-sim#2 ↗')
  assert.equal(segs.at(-1).href, PR)
  assert.equal(segs[0].href, undefined) // no ticket route in this app: the key is text
  assert.equal(text(F.rowNumbers(launch())), 'launch · 1.2s') // the first line is unchanged
})

test('ticket id: while the step is PARKED it lives on the proposal, not on the outputs the resume writes', () => {
  // The whole point of the pointer is to be readable WHILE the coding run is going. Until
  // it resumes, `outputs` is `{proposals: [...]}` — reading `outputs.ticket_id` there
  // printed "ticket —" for the entire life of the run, which is exactly when someone looks.
  const parked = launch({ status: 'awaiting_approval', latency_ms: null, outputs: { proposals: [{ params: { ticket_id: 'WF-31-1' } }] } })
  assert.equal(F.ticketIdOf(parked), 'WF-31-1')
  assert.equal(text(F.ticketLine(parked, coded())), 'ticket WF-31-1 · est. $1.24 · PR checkout-sim#2 ↗')
  // the finished shape still wins, and wins FIRST
  assert.equal(F.ticketIdOf(launch()), 'WF-31-1')
  assert.equal(F.ticketIdOf(launch({ outputs: { ticket_id: 'WF-31-2', proposals: [{ params: { ticket_id: 'WF-31-1' } }] } })), 'WF-31-2')
})

test('ticket id: a half-built proposal renders the placeholder, never a throw', () => {
  // This is a render path. Any of these shapes reaching it must produce a sentence.
  for (const outputs of [{}, { proposals: [] }, { proposals: [{}] }, { proposals: [{ params: {} }] },
    { proposals: 'nope' }, { proposals: [null] }, { proposals: [{ params: { ticket_id: 7 } }] }]) {
    assert.equal(F.ticketIdOf(launch({ outputs })), null, JSON.stringify(outputs))
    assert.equal(F.ticketLine(launch({ outputs }), coded()), null, JSON.stringify(outputs))
  }
  assert.equal(F.ticketIdOf(node()), null) // a step with no outputs at all
})

test('ticket line: "—" while the runner has not priced the ticket; #<id> when the plane has no key', () => {
  const r = coded({ coding: [{ ...TICKET, cost_usd: null, key: null }], coding_cost_usd: null })
  assert.equal(text(F.ticketLine(launch(), r)), 'ticket #WF-31-1 · — · PR checkout-sim#2 ↗')
  // branch mode: no PR, so no PR segment
  assert.equal(text(F.ticketLine(launch(), coded({ coding: [{ ...TICKET, pr_url: '' }] }))), 'ticket WF-31-1 · est. $1.24')
})

test('ticket line: a plane that predates `coding` shows the id alone; a non-launch step has none', () => {
  assert.equal(text(F.ticketLine(launch(), run())), 'ticket WF-31-1')
  assert.equal(F.ticketLine(node(), coded()), null)
  assert.equal(F.ticketLine(launch({ outputs: {} }), coded()), null)
})

test('ticket line: notional on desktop, from the metered steps', () => {
  const r = coded({ node_runs: [node({ metrics: { ...INVESTIGATE, notional: true } }), launch()] })
  assert.equal(text(F.ticketLine(launch(), r)), 'ticket WF-31-1 · ≈$1.24 notional · PR checkout-sim#2 ↗')
})

test('header: the coding spend is its own segment on its own line, after the model cost — never added', () => {
  const segs = F.runNumbers(coded())
  assert.equal(text(segs), '1m 04s · 1 model pass · 9 calls · 13.5k tok · est. $0.184\n+ est. $1.24 coding ↗')
  assert.equal(segs.at(-1).href, PR)
  assert.equal(segs.at(-1).sep, '\n')
  assert.equal(segs.at(-2).text, 'est. $0.184') // the model cost is untouched by the ticket
})

test('header: no coding segment until every launched ticket is priced; no arrow without one PR to open', () => {
  assert.equal(text(F.runNumbers(coded({ coding_cost_usd: null }))), '1m 04s · 1 model pass · 9 calls · 13.5k tok · est. $0.184')
  const two = coded({ coding: [TICKET, { ...TICKET, ticket_id: 'WF-31-2', key: 'WF-31-2', pr_url: 'https://github.com/o/r/pull/3' }], coding_cost_usd: 2.48 })
  assert.equal(F.runNumbers(two).at(-1).text, '+ est. $2.48 coding')
  assert.equal(F.runNumbers(two).at(-1).href, undefined)
  // a run with only a launch step made no model calls itself — and still shows what the ticket cost
  assert.equal(text(F.runNumbers(coded({ cost_usd: null, node_runs: [launch()] }))), '1m 04s · no model calls\n+ est. $1.24 coding ↗')
})
