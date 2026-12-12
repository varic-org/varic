// The step-log dock — NODE_OBSERVABILITY_PLAN "Phase 2", the mock is the contract (R335).
//
// No component-render harness exists for this page (PR-3 §11), so what is pinned here is
// every string the dock composes and every RULE it follows: how each trace kind becomes a
// row, where a `pass 2 of N` divider goes, what an empty dock says and why, and — the one
// the requirement names — that a closed or collapsed dock makes NO trace requests and a
// finished step fetches exactly once. The React files render these results generically, so
// they cannot drift from what is tested.
//
// Run: npm test -w apps/frontend

import { test, describe } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'node-log-dock-'))
const TAB = join(here, '../src/pages/DevToolsPage/WorkflowsTab')

// The rows module reuses nodeLogFormat, which reuses chat's formatCost — the same chain
// node_log_format.test.mjs compiles, so the dollar figures here are the real ones.
const familyUrl = pathToFileURL(join(here, '../test-support/chat_family.mjs')).href
writeFileSync(join(out, 'messages.mjs'), `import f from '${familyUrl}'\nexport const formatCost = f.formatCost\n`)
const compile = (name, rewrite = s => s) => {
  const src = rewrite(readFileSync(join(TAB, `${name}.ts`), 'utf8'))
  writeFileSync(join(out, `${name}.mjs`), transformSync(src, { loader: 'ts', format: 'esm' }).code)
}
compile('nodeLogFormat', s => s.replace("'../ChatTab/messages'", "'./messages.mjs'"))
// ...and names a model through the picker's one label, bundled with the registry it reads.
const { bundleTo } = await import('../test-support/ts_bundle.mjs')
bundleTo(join(here, '../src/components/ModelPicker/gateway.ts'), join(out, 'gateway.mjs'))
compile('sourceReasons')
compile('nodeLogRows', s => s.replace("'./nodeLogFormat'", "'./nodeLogFormat.mjs'").replace("'./sourceReasons'", "'./sourceReasons.mjs'").replace("'../../../components/ModelPicker/gateway'", "'./gateway.mjs'"))
compile('nodeLogRules')
const R = await import(join(out, 'nodeLogRows.mjs'))
const D = await import(join(out, 'nodeLogRules.mjs'))

const text = segs => segs.map((s, i) => (i === 0 ? '' : s.sep ?? ' · ') + s.text).join('')

/** The mock's investigate step, as PR-1 writes it and PR-6 stamps it. */
const METRICS = {
  kind: 'metrics', t: 62.0, passes: 1, turns: 3, calls: 9,
  input_tokens: 500, cache_read: 11_900, cache_write: 0, output_tokens: 1_100,
  model: 'claude-opus-4-8', cost_usd: 0.184,
}
const { kind: _k, t: _t, ...INVESTIGATE } = METRICS
const row = (over = {}) => ({ id: 1, node_id: 'investigate', node_type: 'agent', status: 'done', latency_ms: 62_000, metrics: INVESTIGATE, inputs: {}, outputs: {}, error: '', ...over })

// ─── one event → one row ───────────────────────────────────────────────────────
describe('NodeLogRow', () => {
  test('a file read: kind, path, size — and the time column as +S.Ss', () => {
    const r = R.shapeEvent({ kind: 'tool', t: 2.1, tool: 'read_file', path: 'README.md', chars: 1659 })
    assert.deepEqual([r.t, r.kind, r.message, r.end, r.tone], ['+2.1s', 'read', 'README.md', '1,659 chars', undefined])
  })

  test('a failed read is a danger row with the ! marker after the path', () => {
    const r = R.shapeEvent({ kind: 'tool', t: 4.0, tool: 'read_file', path: 'app/checkout.py', error: 'the PATH does not exist at this ref' })
    assert.equal(r.message, 'app/checkout.py  ! the PATH does not exist at this ref')
    assert.equal(r.tone, 'danger')
    assert.equal(r.end, '')
    // no path at all (the tool was refused before it had one)
    assert.equal(R.shapeEvent({ kind: 'tool', tool: 'read_file', error: 'no path' }).message, '! no path')
  })

  test('a missing t renders as +— rather than a made-up zero', () => {
    assert.equal(R.shapeEvent({ kind: 'tool', tool: 'read_file', path: 'a.py', chars: 3 }).t, '+—')
    assert.equal(R.fmtT(undefined), '+—')
    assert.equal(R.fmtT(0), '+0.0s')
    assert.equal(R.fmtT(118), '+118.0s')
  })

  test('sources: the ones used, and how many were not reached', () => {
    assert.equal(R.shapeEvent({ kind: 'sources', t: 0, used: ['honeycomb', 'betterstack'], not_reached: [] }).message, 'honeycomb · betterstack')
    const r = R.shapeEvent({ kind: 'sources', used: ['honeycomb'], not_reached: [{ name: 'sentry' }] })
    assert.equal(r.kind, 'sources')
    assert.equal(r.end, '1 not reached')
    assert.equal(R.shapeEvent({ kind: 'sources', used: [], not_reached: [] }).message, 'none')
  })

  test('sources: each not-reached source expands to its own sentence', () => {
    const r = R.shapeEvent({ kind: 'sources', used: [], not_reached: [
      { name: 'Sentry', reason: 'nobody has signed in — connect it in Integrations', id: '7' }] })
    assert.equal(r.end, '1 not reached')
    assert.equal(r.reasons.length, 1)
    assert.equal(r.reasons[0].href, '/devtools?tab=integrations&conn=7')
    assert.equal(R.shapeEvent({ kind: 'sources', used: ['x'], not_reached: [] }).reasons, undefined)
  })

  test('tools_target: which tools, aimed at which repo', () => {
    const r = R.shapeEvent({ kind: 'tools_target', t: 0.4, repo: 'varic-org/checkout-sim', tools: ['read_file'] })
    assert.deepEqual([r.kind, r.message], ['tools', 'read_file → varic-org/checkout-sim'])
  })

  test('a source call: the source is the kind, the tool and its args the message', () => {
    const r = R.shapeEvent({ kind: 'tool', t: 3.2, tool: 'sentry__search_issues', source: 'sentry', args: '{"query": "500"}', chars: 812 })
    assert.deepEqual([r.kind, r.message, r.end, r.tone], ['sentry', 'sentry__search_issues {"query": "500"}', '812 chars', undefined])
    const e = R.shapeEvent({ kind: 'tool', tool: 'sentry__search_issues', source: 'sentry', args: '{}', error: 'timed out after 30s' })
    assert.deepEqual([e.kind, e.message, e.tone], ['sentry', 'sentry__search_issues {}  ! timed out after 30s', 'danger'])
    const w = R.shapeEvent({ kind: 'tool', tool: 'sentry__search_issues', source: 'sentry', error: 'withdrawn', note: 'this step reached its 60-call source budget' })
    assert.equal(w.message, 'sentry__search_issues  ! withdrawn')
  })

  test('sources_capped: which ceiling and what was spent; the connector shape keeps its note', () => {
    const c = R.shapeEvent({ kind: 'sources_capped', ceiling: 'calls', calls: 60, cap: 60, note: 'reached its 60-call source budget' })
    assert.deepEqual([c.kind, c.message, c.tone], ['sources', 'capped · calls · 60/60 calls', 'warning'])
    assert.equal(R.shapeEvent({ kind: 'sources_capped', ceiling: 'minutes', seconds: 612, cap: 10 }).message, 'capped · minutes · 612s/10 min')
    assert.equal(R.shapeEvent({ kind: 'sources_capped', note: 'this step ran out of time', calls: 4 }).message, 'capped · this step ran out of time')
  })

  test('sources_unreachable is a danger row naming what was lost and why', () => {
    const r = R.shapeEvent({ kind: 'sources_unreachable', names: ['sentry', 'logs'], note: 'sentry did not answer 3 calls in a row' })
    assert.deepEqual([r.kind, r.message, r.tone], ['sources', 'lost · sentry, logs — sentry did not answer 3 calls in a row', 'danger'])
  })

  test('tools_capped and tools_withdrawn are warning rows on the tools kind', () => {
    const c = R.shapeEvent({ kind: 'tools_capped', ran: 12, cap: 12, note: 'this step reached the 12-call tool budget' })
    assert.deepEqual([c.kind, c.message, c.tone], ['tools', 'capped · 12/12', 'warning'])
    const w = R.shapeEvent({ kind: 'tools_withdrawn', tools: ['acme__nested'], note: 'acme__nested refused by the vendor' })
    assert.deepEqual([w.kind, w.message, w.tone], ['tools', 'withdrawn · acme__nested — acme__nested refused by the vendor', 'warning'])
  })

  test('sources_used is the bold summary line', () => {
    const r = R.shapeEvent({ kind: 'sources_used', t: 61.5, calls: 9, seconds: 61.5, tools: ['honeycomb · run_query'] })
    assert.deepEqual([r.kind, r.message, r.tone], ['sources', '9 calls · 61.5s', 'strong'])
    assert.equal(R.shapeEvent({ kind: 'sources_used', calls: 1, seconds: 4, tools: [] }).message, '1 call · 4s')
  })

  test('a shape miss is a warning that says retrying — unless it was the last word', () => {
    const ev = { kind: 'shape_miss', t: 59.0, attempt: 1, why: 'unparseable JSON' }
    assert.deepEqual([R.shapeEvent(ev).kind, R.shapeEvent(ev).message, R.shapeEvent(ev).tone], ['shape', 'unparseable JSON — retrying', 'warning'])
    // the trace ends on it and the step is over: nothing retried
    assert.equal(R.shapeEvent(ev, { last: true, live: false }).message, 'unparseable JSON')
    // the trace ends on it but the step is still running: a retry is coming
    assert.equal(R.shapeEvent(ev, { last: true, live: true }).message, 'unparseable JSON — retrying')
  })

  test('agent: model · shaped · attempts; a stub is a danger row', () => {
    assert.equal(R.shapeEvent({ kind: 'agent', t: 62, model: 'claude-opus-4-8', shaped: true, attempts: 1 }).message, 'claude-opus-4-8 · shaped · 1 attempt')
    assert.equal(R.shapeEvent({ kind: 'agent', model: 'claude-opus-4-8', shaped: true, attempts: 2 }).message, 'claude-opus-4-8 · shaped · 2 attempts')
    assert.equal(R.shapeEvent({ kind: 'agent', model: 'claude-opus-4-8' }).message, 'claude-opus-4-8')
    // A gateway's stored id reads as the closed picker says it, never raw.
    assert.equal(R.shapeEvent({ kind: 'agent', model: 'openrouter/openai/gpt-4o-mini', shaped: true }).message, 'gpt-4o-mini · via OpenRouter · shaped')
    const stub = R.shapeEvent({ kind: 'agent', stub: true, error: 'no key' })
    assert.deepEqual([stub.message, stub.tone], ['stub · no key', 'danger'])
    assert.equal(R.shapeEvent({ kind: 'agent', stub: true, note: 'agent skipped' }).message, 'stub · agent skipped')
  })

  test('confidence_capped is a warning with the note', () => {
    const r = R.shapeEvent({ kind: 'confidence_capped', from: 'confirmed', to: 'suspected', note: '1 source(s) could not be reached' })
    assert.deepEqual([r.kind, r.message, r.tone], ['conf', 'capped · 1 source(s) could not be reached', 'warning'])
  })

  test('metrics: the pass line with the cached suffix and the real dollar formatter', () => {
    const r = R.shapeEvent(METRICS)
    assert.deepEqual([r.kind, r.message, r.tone], ['pass', '3 turns · 13.5k tok (11.9k cached) · est. $0.184', 'strong'])
    assert.equal(R.shapeEvent({ ...METRICS, turns: 1, notional: true }).message, '1 turn · 13.5k tok (11.9k cached) · ≈$0.184 notional')
  })

  test('an unknown kind is rendered as other with its payload — never dropped', () => {
    const r = R.shapeEvent({ kind: 'bughunter_unknown', t: 3, n: 3, cap: 2 })
    assert.deepEqual([r.kind, r.message], ['other', 'bughunter_unknown {"n":3,"cap":2}'])
    assert.equal(R.shapeEvent({ kind: 'skipped' }).message, 'skipped')
  })
})

// ─── the rows of a whole trace ─────────────────────────────────────────────────
describe('NodeLogRows', () => {
  const pass1 = [
    { kind: 'sources', t: 0, used: ['honeycomb'], not_reached: [] },
    { kind: 'tool', t: 2.1, tool: 'read_file', path: 'README.md', chars: 1659 },
    { kind: 'sources_used', t: 58, calls: 8, seconds: 58, tools: [] },
    METRICS,
  ]
  test('one pass has no divider and every event has a row', () => {
    const lines = R.logLines([...pass1, { kind: 'agent', t: 62, model: 'm', shaped: true, attempts: 1 }], { live: false })
    assert.equal(lines.length, 5)
    assert.ok(lines.every(l => !('pass' in l)))
  })

  test('a retry: the divider sits after the first pass\'s own shape miss, before the second pass\'s work', () => {
    const events = [
      ...pass1,
      { kind: 'shape_miss', t: 59, attempt: 1, why: 'unparseable JSON' },
      { kind: 'sources', t: 59.4, used: ['honeycomb'], not_reached: [] },
      { kind: 'tool', t: 61, tool: 'read_file', path: 'README.md', chars: 1659 },
      { ...METRICS, t: 120 },
      { kind: 'agent', t: 120.1, model: 'm', shaped: true, attempts: 2 },
    ]
    const lines = R.logLines(events, { live: false })
    assert.equal(lines.length, events.length + 1)
    assert.equal(lines[5].pass, 'pass 2 of 2')
    assert.equal(lines[4].kind, 'shape')
    assert.equal(lines[4].message, 'unparseable JSON — retrying')
    assert.equal(lines[6].kind, 'sources')
    assert.ok(lines.every((l, i) => l.key !== undefined && lines.findIndex(o => o.key === l.key) === i), 'keys are unique')
  })

  test('a live second pass with no metrics yet still counts as a pass', () => {
    const events = [...pass1, { kind: 'shape_miss', t: 59, attempt: 1, why: 'x' }, { kind: 'sources', t: 59.4, used: ['honeycomb'], not_reached: [] }]
    const lines = R.logLines(events, { live: true })
    assert.equal(lines[5].pass, 'pass 2 of 2')
    assert.equal(lines[4].message, 'x — retrying')
  })

  test('a failed step whose last word is the shape miss does not claim a retry', () => {
    const lines = R.logLines([...pass1, { kind: 'shape_miss', t: 59, attempt: 2, why: 'twice' }], { live: false })
    assert.equal(lines[4].message, 'twice')
    assert.equal(lines.length, 5)
  })
})

// ─── what an empty dock says ───────────────────────────────────────────────────
describe('NodeLogEmpty', () => {
  const E = (nr, events = [], waits = []) => R.emptyState(nr, events, waits)
  test('pending: not started, and what it waits on', () => {
    assert.equal(E(row({ status: 'pending' }), [], ['Investigate']), "Hasn't started — waiting on Investigate.")
    assert.equal(E(row({ status: 'pending' }), [], ['A', 'B']), "Hasn't started — waiting on A, B.")
    assert.equal(E(row({ status: 'pending' })), "Hasn't started.")
    // no row at all is the same thing: the engine has not reached it
    assert.equal(E(undefined, [], ['Investigate']), "Hasn't started — waiting on Investigate.")
  })
  test('skipped, trigger, gate, launch', () => {
    assert.equal(E(row({ status: 'skipped' })), 'Skipped — never ran. No step upstream reached it.')
    assert.equal(
      E(row({ status: 'skipped', outputs: { not_reached: "`check` selected 'no', so the edge labelled 'yes' was not followed" } })),
      "Skipped — never ran. `check` selected 'no', so the edge labelled 'yes' was not followed",
    )
    assert.equal(E(row({ node_type: 'trigger', metrics: null })), 'A trigger records the payload it received, in the run panel.')
    assert.equal(E(row({ node_type: 'gate', metrics: null })), 'A gate records one thing: who decided, and when.')
    assert.equal(E(row({ node_type: 'gate', metrics: null, status: 'awaiting_approval' })), 'Waiting for a decision — approve or reject it in the run panel.')
    assert.equal(
      E(row({ node_type: 'gate', metrics: null, outputs: { proposals: [{}, {}, {}], results: [{ decision: 'approved' }, { decision: 'approved' }, { decision: 'rejected' }], posted_as: 'varic-bot' } })),
      'A gate records one thing: who decided, and when. Decided as varic-bot — 2 approved, 1 rejected.',
    )
    assert.equal(
      E(row({ node_type: 'launch_run', metrics: null, outputs: { ticket_id: 'WF-31-1' } })),
      "This step launched a coding run. Its own log lives on ticket WF-31-1 — the number in the header is the ticket's, linked and not summed.",
    )
  })
  test('a PARKED launch names the real ticket — the id is on the proposal until the run resumes', () => {
    // While the coding run is going, outputs is {proposals: [...]}: the id the sentence
    // needs is `proposals[0].params.ticket_id`. Reading `outputs.ticket_id` there said
    // "lives on ticket —" for the whole time anybody was watching.
    assert.equal(
      E(row({ node_type: 'launch_run', metrics: null, status: 'awaiting_approval', outputs: { proposals: [{ params: { ticket_id: 'WF-31-1' } }] } })),
      "This step launched a coding run. Its own log lives on ticket WF-31-1 — the number in the header is the ticket's, linked and not summed.",
    )
  })
  test('a launch with no id yet, or a half-built proposal, says "—" and never throws', () => {
    const dash = "This step launched a coding run. Its own log lives on ticket — — the number in the header is the ticket's, linked and not summed."
    for (const outputs of [{}, { proposals: [] }, { proposals: [{}] }, { proposals: [null] }, { proposals: 'nope' }]) {
      assert.equal(E(row({ node_type: 'launch_run', metrics: null, outputs })), dash, JSON.stringify(outputs))
    }
  })
  test('a finished step with nothing in its trace: no model, or no trace', () => {
    assert.equal(E(row({ node_type: 'action', metrics: null })), 'This step calls no model. What it posted is in the run panel.')
    assert.equal(E(row()), 'No trace — recorded for runs after this shipped.')
    assert.equal(E(row({ metrics: undefined })), 'No trace — recorded for runs after this shipped.')
    assert.equal(E(row({ status: 'failed' })), 'No trace — recorded for runs after this shipped.')
  })
  test('rows win: any event means no empty state, and a running step waits in silence', () => {
    assert.equal(E(row({ node_type: 'action', metrics: null }), [{ kind: 'read' }]), null)
    assert.equal(E(row()), 'No trace — recorded for runs after this shipped.')
    assert.equal(E(row({ status: 'running', metrics: undefined })), null)
  })
  test('waitsOn: the labels of the steps feeding this one', () => {
    const edges = [{ source: 'a', target: 'b' }, { source: 'c', target: 'b' }, { source: 'b', target: 'd' }]
    assert.deepEqual(R.waitsOn('b', edges, id => id.toUpperCase()), ['A', 'C'])
    assert.deepEqual(R.waitsOn('a', edges, id => id), [])
  })
})

// ─── the header's numbers ──────────────────────────────────────────────────────
describe('NodeLogHeader', () => {
  const run = { node_runs: [], coding: [{ ticket_id: 'WF-31-1', key: 'WF-31-1', cost_usd: 1.24, pr_url: 'https://github.com/o/checkout-sim/pull/2' }] }
  test('a model step: the row numbers without the type word, cached suffix on', () => {
    assert.equal(text(R.headerNumbers(row(), run)), '1m 02s · 1 pass · 9 calls · 13.5k tok (11.9k cached) · est. $0.184')
  })
  test('pending / skipped / launch', () => {
    assert.equal(text(R.headerNumbers(row({ status: 'pending', latency_ms: null, metrics: undefined }), run)), 'not started')
    assert.equal(text(R.headerNumbers(undefined, run)), 'not started')
    assert.equal(text(R.headerNumbers(row({ status: 'skipped', latency_ms: null, metrics: undefined }), run)), 'skipped — not reached')
    assert.equal(
      text(R.headerNumbers(row({ node_type: 'launch_run', latency_ms: 1200, metrics: null, outputs: { ticket_id: 'WF-31-1' } }), run)),
      '1.2s · ticket WF-31-1 · est. $1.24 · PR checkout-sim#2 ↗',
    )
    // parked: the id is on the proposal, and the header line must not go missing
    assert.equal(
      text(R.headerNumbers(row({ node_type: 'launch_run', status: 'awaiting_approval', latency_ms: 1200, metrics: null, outputs: { proposals: [{ params: { ticket_id: 'WF-31-1' } }] } }), run)),
      '1.2s · ticket WF-31-1 · est. $1.24 · PR checkout-sim#2 ↗',
    )
  })
})

// ─── the poll policy ───────────────────────────────────────────────────────────
function fakeTimers() {
  let now = 0, seq = 0
  const due = new Map()
  return {
    setTimeout: (fn, ms) => { const id = ++seq; due.set(id, { at: now + ms, fn }); return id },
    clearTimeout: id => { due.delete(id) },
    async advance(ms) {
      now += ms
      for (const [id, { at, fn }] of [...due].sort((a, b) => a[1].at - b[1].at)) {
        if (at > now) break
        due.delete(id); fn(); await flush()
      }
    },
    pending: () => due.size,
  }
}
const flush = () => new Promise(r => setTimeout(r, 0))

function harness({ open = true, collapsed = false, live = false, results = [] } = {}) {
  const timers = fakeTimers()
  const calls = []
  const got = []
  const errors = []
  let n = 0
  const fetch = () => {
    calls.push(++n)
    const r = results[calls.length - 1] ?? []
    return r instanceof Error ? Promise.reject(r) : Promise.resolve(r)
  }
  const stop = D.startTrace({
    open, collapsed, live, intervalMs: 5000, fetch, timers,
    onEvents: ev => got.push(ev), onError: e => errors.push(e),
  })
  return { timers, calls, got, errors, stop }
}

describe('NodeLogDock', () => {
  test('a_closed_dock_makes_no_trace_requests', async () => {
    const closed = harness({ open: false, live: true })
    await closed.timers.advance(20_000)
    assert.equal(closed.calls.length, 0)
    assert.equal(closed.timers.pending(), 0)
    const collapsed = harness({ open: true, collapsed: true, live: true })
    await collapsed.timers.advance(20_000)
    assert.equal(collapsed.calls.length, 0)
  })

  test('a finished step fetches exactly once and never polls', async () => {
    const h = harness({ live: false, results: [[{ kind: 'a' }]] })
    await flush()
    assert.equal(h.calls.length, 1)
    assert.deepEqual(h.got, [[{ kind: 'a' }]])
    await h.timers.advance(60_000)
    assert.equal(h.calls.length, 1)
    assert.equal(h.timers.pending(), 0)
  })

  test('a live step fetches now and then once per interval; stopping ends it', async () => {
    const h = harness({ live: true, results: [[], [{ kind: 'a' }], [{ kind: 'a' }, { kind: 'b' }]] })
    await flush()
    assert.equal(h.calls.length, 1)
    await h.timers.advance(4_999)
    assert.equal(h.calls.length, 1)
    await h.timers.advance(1)
    assert.equal(h.calls.length, 2)
    await h.timers.advance(5_000)
    assert.equal(h.calls.length, 3)
    assert.equal(h.got.length, 3)
    h.stop()
    await h.timers.advance(50_000)
    assert.equal(h.calls.length, 3)
    assert.equal(h.timers.pending(), 0)
  })

  test('a failed fetch reports the error, keeps going, and a result that lands after stop is dropped', async () => {
    const h = harness({ live: false, results: [new Error('502'), [{ kind: 'a' }]] })
    await flush()
    assert.equal(h.errors.length, 1)
    assert.equal(h.got.length, 0)
    await h.timers.advance(5_000)
    assert.equal(h.calls.length, 2)
    assert.deepEqual(h.got, [[{ kind: 'a' }]])
    assert.equal(h.timers.pending(), 0, 'a finished step stops after the first success')
    // stop while the first fetch is in flight: its result never reaches the caller
    const h2 = harness({ live: true, results: [[{ kind: 'a' }]] })
    h2.stop()
    await flush()
    assert.equal(h2.calls.length, 1)
    assert.equal(h2.got.length, 0)
    assert.equal(h2.timers.pending(), 0)
  })
})

// ─── follow / pin ──────────────────────────────────────────────────────────────
describe('NodeLogFollow', () => {
  const s0 = D.FOLLOW_INITIAL
  test('starts following; scrolling up more than 40px pauses; back to the bottom re-follows', () => {
    assert.deepEqual(s0, { following: true, newCount: 0 })
    const up = D.followReduce(s0, { type: 'scroll', fromBottom: 41 })
    assert.equal(up.following, false)
    assert.equal(D.followReduce(s0, { type: 'scroll', fromBottom: 39 }).following, true)
    const back = D.followReduce({ following: false, newCount: 4 }, { type: 'scroll', fromBottom: 0 })
    assert.deepEqual(back, { following: true, newCount: 0 })
  })
  test('new lines while paused count up; while following they do not; re-pin clears', () => {
    const paused = { following: false, newCount: 0 }
    assert.equal(D.followReduce(paused, { type: 'arrived', n: 3 }).newCount, 3)
    assert.equal(D.followReduce({ following: false, newCount: 3 }, { type: 'arrived', n: 2 }).newCount, 5)
    assert.equal(D.followReduce(s0, { type: 'arrived', n: 3 }).newCount, 0)
    assert.deepEqual(D.followReduce({ following: false, newCount: 5 }, { type: 'repin' }), { following: true, newCount: 0 })
  })
  test('the pill\'s words', () => {
    assert.equal(D.newLinesLabel(1), '↓ 1 new line')
    assert.equal(D.newLinesLabel(4), '↓ 4 new lines')
  })
})

// ─── Esc ───────────────────────────────────────────────────────────────────────
describe('NodeLogEsc', () => {
  test('expanded → collapse; collapsed → close; no dock → close the run', () => {
    assert.equal(D.escNext({ open: true, collapsed: false }), 'collapse')
    assert.equal(D.escNext({ open: true, collapsed: true }), 'close')
    assert.equal(D.escNext({ open: false, collapsed: false }), 'closeRun')
  })
})

// ─── height ────────────────────────────────────────────────────────────────────
describe('NodeLogHeight', () => {
  test('clamp: 120 floor, 80% of the canvas ceiling, default 260', () => {
    assert.equal(D.DOCK_DEFAULT_H, 260)
    assert.equal(D.clampHeight(50, 1000), 120)
    assert.equal(D.clampHeight(900, 1000), 800)
    assert.equal(D.clampHeight(300, 1000), 300)
    // a canvas shorter than the floor allows: the floor wins, the dock never vanishes
    assert.equal(D.clampHeight(300, 100), 120)
    // pre-layout (no container yet): floor only
    assert.equal(D.clampHeight(900, 0), 900)
  })
  test('persistence: one key, restore falls back, a throwing storage is survived', () => {
    const store = new Map()
    const ls = { getItem: k => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) }
    assert.equal(D.restoreHeight(ls), 260)
    D.saveHeight(ls, 333)
    assert.equal(store.size, 1)
    assert.equal(D.restoreHeight(ls), 333)
    store.set([...store.keys()][0], 'garbage')
    assert.equal(D.restoreHeight(ls), 260)
    const boom = { getItem: () => { throw new Error('denied') }, setItem: () => { throw new Error('denied') } }
    assert.equal(D.restoreHeight(boom), 260)
    assert.doesNotThrow(() => D.saveHeight(boom, 300))
    assert.equal(D.restoreHeight(undefined), 260)
  })
})
