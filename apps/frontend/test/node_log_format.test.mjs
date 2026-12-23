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

test('header: notional when every metered step is notional', () => {
  const r = run({ node_runs: [node({ metrics: { ...INVESTIGATE, notional: true } })] })
  assert.equal(F.runNumbers(r).at(-1).text, '≈$0.184 notional')
  // the roll-up reads the run row's cost_usd verbatim
  assert.equal(F.runNumbers(run({ cost_usd: 0.184 })).at(-1).text, 'est. $0.184')
})
