// Test server's decision layer (`ConnectProvider/server/endpointChecks.ts`): how rows merge as they stream
// in, what each chip says, what the verdict says, and when Save may fire. The module is a
// React-free leaf with type-only imports, so esbuild strips the types and node runs the real
// code (the endpoint_state.test.mjs pattern).
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
import { loadTs } from '../test-support/ts_bundle.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'endpoint-checks-test-'))
const file = join(out, 'endpointChecks.mjs')
writeFileSync(file, transformSync(
  readFileSync(join(here, '../src/components/ConnectProvider/server/endpointChecks.ts'), 'utf8'),
  { loader: 'ts', format: 'esm' },
).code)
const C = await import(file)

const row = (id, status, more = {}) => ({
  id, title: id.replace(/_/g, ' '), tier: 'required', status, reason: '', passed: null, total: null,
  cases: [], requests: [], note: '', features: '', explain: '', seq: 1, ...more,
})
const run = (more = {}) => ({
  run_id: 'r', state: 'done', seq: 0, tested_model: 'qwen3:8b', requested_model: 'qwen3:8b',
  rows: [], error: '', verdict: 'ready', blocking: [], unfinished: [], unconfirmed: [], warnings: [], models: [], embedding_models: [],
  needs_model: false, requests: 31, min_window: 10000, wire: 'messages', queued_s: 0, note: '', http_note: '', ...more,
})

test('rows merge by id, idempotently and in seq order, whatever order pages arrive in', () => {
  const a = row('a', 'passed', { seq: 1 }), b = row('b', 'failed', { seq: 2 })
  const once = C.mergeRows([b], [a])
  assert.deepEqual(once.map(r => r.id), ['a', 'b'])
  assert.deepEqual(C.mergeRows(once, [a, b]), once)
  assert.equal(C.lastSeq(once), 2)
})

test('every status has a chip, and the tone follows the tier', () => {
  for (const s of ['passed', 'failed', 'unsupported', 'inconclusive', 'skipped']) {
    assert.ok(C.chip(row('x', s)).label)
  }
  assert.deepEqual(C.chip(row('x', 'passed')), { label: 'Passed', tone: 'success' })
  assert.deepEqual(C.chip(row('x', 'failed')), { label: 'Failed', tone: 'danger' })
  assert.equal(C.chip(row('x', 'failed', { tier: 'recommended' })).tone, 'warning')
  assert.equal(C.chip(row('x', 'failed', { tier: 'optional' })).tone, 'neutral')
  assert.equal(C.chip(row('x', 'inconclusive')).tone, 'warning')
  assert.equal(C.chip(row('x', 'skipped')).tone, 'neutral')
})

test('Unsupported is amber, not grey', () => {
  assert.deepEqual(C.chip(row('agent_path', 'unsupported')), { label: 'Unsupported', tone: 'warning' })
})

test('a multi-case check shows n/3, and 2/3 is a warning', () => {
  assert.deepEqual(C.chip(row('x', 'passed', { passed: 3, total: 3 })), { label: 'Passed · 3/3', tone: 'success' })
  assert.deepEqual(C.chip(row('x', 'passed', { passed: 2, total: 3 })), { label: 'Passed · 2/3', tone: 'warning' })
  assert.equal(C.chip(row('x', 'failed', { passed: 1, total: 3 })).label, 'Failed · 1/3')
})

test('live rows sort into Must fix and Warnings by the server rule', () => {
  assert.equal(C.bucket(row('tool_call', 'failed')), 'block')
  assert.equal(C.bucket(row('agent_path', 'unsupported')), 'block')
  assert.equal(C.bucket(row('plain_reply', 'inconclusive')), 'warn')
  assert.equal(C.bucket(row('speed', 'failed', { tier: 'recommended' })), 'warn')
  assert.equal(C.bucket(row('images', 'failed', { tier: 'optional' })), 'info')
  assert.equal(C.bucket(row('x', 'skipped', { tier: 'recommended', reason: 'Time ran out' })), 'warn')
  assert.equal(C.bucket(row('x', 'skipped', { reason: 'Needs a working connection' })), 'info')
  assert.equal(C.bucket(row('x', 'passed', { passed: 2, total: 3 })), 'warn')
})

test('Save fires only on a finished run that nothing blocks', () => {
  assert.equal(C.canSave(null), false)
  assert.equal(C.canSave(run()), true)
  assert.equal(C.canSave(run({ verdict: 'ready_with_warnings' })), true)
  assert.equal(C.canSave(run({ verdict: 'not_ready', blocking: ['tool_call'] })), false)
  assert.equal(C.canSave(run({ verdict: 'stopped', state: 'cancelled' })), false)
  assert.equal(C.canSave(run({ state: 'running', verdict: '' })), false)
  assert.equal(C.canSave(run({ state: 'failed', verdict: '' })), false)
})

test('the Test button counts up while running, and names the new model when stale', () => {
  assert.equal(C.testLabel(null, 23), 'Test server')
  assert.equal(C.testLabel(run({ state: 'running', rows: [row('a', 'passed'), row('b', 'passed')] }), 23), 'Checking 3 of 23…')
  assert.equal(C.testLabel(run(), 23), 'Test again')
  assert.equal(C.testLabel(run(), 23, 'llama3'), 'Test again for llama3')
})

test('Ready, Ready with warnings, Not ready — in the spec\'s words', () => {
  assert.deepEqual(C.verdictOf(run(), 23), {
    tone: 'ok', title: 'Ready.', body: 'This model passed everything Varic needs.', names: [],
  })
  const warned = C.verdictOf(run({
    verdict: 'ready_with_warnings', warnings: [{ id: 'plain_reply', kind: 'unconfirmed' }],
    rows: [row('plain_reply', 'inconclusive', { title: 'Answers a message' })],
  }), 23)
  assert.equal(warned.title, 'Ready, with 1 warning.')
  assert.equal(warned.body, "You can save. Answers a message couldn't be confirmed — your server didn't answer in time. It may still work.")
  const blocked = C.verdictOf(run({
    verdict: 'not_ready', blocking: ['window', 'tool_call'],
    rows: [row('window', 'failed', { title: 'Enough room to work' }), row('tool_call', 'failed', { title: 'Calls a tool' })],
  }), 23)
  assert.equal(blocked.tone, 'bad')
  assert.equal(blocked.body, "qwen3:8b failed 2 checks Varic needs: Enough room to work, Calls a tool. Pick another model or change your server's settings, then test again.")
  assert.deepEqual(blocked.names.map(n => n.id), ['window', 'tool_call'])
})

test('a required check the clock never reached blocks with "test again", not "fix"', () => {
  const v = C.verdictOf(run({
    verdict: 'not_ready', blocking: ['agent_path'], unfinished: ['agent_path'],
    rows: [row('agent_path', 'skipped', { title: 'Runs agents', reason: 'Time ran out' })],
  }), 23)
  assert.equal(v.title, 'Couldn’t confirm.')
  assert.equal(v.body, 'Time ran out before Runs agents. Test again — the model is loaded now, so the second run is usually faster.')
  assert.equal(C.bucket(row('agent_path', 'skipped', { reason: 'Time ran out' })), 'block')
})

test('a connection failure says the check\'s own sentence', () => {
  const v = C.verdictOf(run({
    verdict: 'not_ready', blocking: ['key_accepted'],
    rows: [row('reachable', 'passed'), row('key_accepted', 'failed', { reason: 'Your server rejected that key (HTTP 401).' })],
  }), 23)
  assert.equal(v.body, 'Your server rejected that key (HTTP 401).')
})

test('stopped and interrupted runs say what happened, and nothing is focal while running', () => {
  const stopped = C.verdictOf(run({
    state: 'cancelled', verdict: 'stopped',
    rows: [row('a', 'passed'), row('b', 'skipped', { reason: 'Stopped' })],
  }), 23)
  assert.equal(stopped.body, '1 of 23 checks ran before you stopped the test. Test again to finish — you can save once it does.')
  assert.equal(C.verdictOf(run({ state: 'failed', error: 'Interrupted.' }), 23).body, 'Interrupted.')
  assert.equal(C.verdictOf(run({ state: 'running' }), 23), null)
})

test('warning sentences: one per cause, the clock folded into one', () => {
  const lines = C.warningSentences(run({
    rows: [row('plain_reply', 'inconclusive', { title: 'Answers a message' }),
      row('tool_choice', 'passed', { title: 'Picks the right tool', passed: 2, total: 3 }),
      row('speed', 'skipped', { tier: 'recommended', reason: 'Time ran out' }),
      row('stop', 'skipped', { tier: 'recommended', reason: 'Time ran out' })],
    warnings: [
      { id: 'plain_reply', kind: 'unconfirmed' }, { id: 'tool_choice', kind: 'partial' },
      { id: 'speed', kind: 'time_ran_out' }, { id: 'stop', kind: 'time_ran_out' },
    ],
  }))
  assert.deepEqual(lines, [
    "Answers a message couldn't be confirmed — your server didn't answer in time. It may still work.",
    'Picks the right tool: got 2 of 3 right, so it may sometimes pick wrong.',
    "Time ran out before 2 checks; they're marked Skipped.",
  ])
})

test('the meta line names the model, and why when nobody picked one', () => {
  assert.equal(C.metaLine(run(), 'localhost:11434', 72), 'Tested qwen3:8b on localhost:11434 · 1 min 12 s')
  assert.equal(C.metaLine(run({ requested_model: '' }), 'h', 3),
    'Tested qwen3:8b — the first model your server lists. Pick another above to test it instead.')
})

test('the footer counts the requests and says none went to a vendor', () => {
  assert.equal(C.provenance(run()), 'Everything stayed on your server — Varic sent it 31 test requests. Nothing went to a vendor.')
})

test('picking another model makes the results stale; picking the one tested does not', () => {
  const r = run({ requested_model: '', tested_model: 'qwen3:8b', models: ['nomic', 'qwen3:8b', 'llama3'], embedding_models: ['nomic'] })
  assert.deepEqual(C.chatModels(r), ['qwen3:8b', 'llama3'])
  assert.equal(C.staleFor(r, '', ''), '')
  assert.equal(C.staleFor(r, '', 'qwen3:8b'), '')
  assert.equal(C.staleFor(r, '', 'llama3'), 'llama3')
  assert.equal(C.staleFor(run({ requested_model: 'llama3' }), 'llama3', ''), 'the first model your server lists')
  assert.equal(C.staleFor(null, '', 'x'), '')
})

test('the Models tab says per model whether it passed; no record means nothing is tested', () => {
  const checks = { v: 2, models: { a: { verdict: 'ready' }, b: { verdict: 'not_ready' }, c: { verdict: 'ready_with_warnings' } } }
  assert.deepEqual(C.modelChip(checks, 'a'), { label: 'Ready', tone: 'success', usable: true })
  assert.equal(C.modelChip(checks, 'b').usable, false)
  assert.equal(C.modelChip(checks, 'c').usable, true)
  assert.deepEqual(C.modelChip(checks, 'z'), { label: 'Not tested', tone: 'neutral', usable: false })
  assert.deepEqual(C.modelChip({}, 'a'), { label: 'Not tested', tone: 'neutral', usable: false })
})

test('the picker shows an untested model on the project\'s server, disabled, with the way forward (D2)', async () => {
  // The catalog reads the provider registry: bundled with it, not transformed alone.
  const P = await loadTs('../src/components/ModelPicker/catalog.ts')
  const m = (caps) => ({ id: 'endpoint/x', name: 'x', provider: 'endpoint', runtime: 'endpoint', capabilities: caps })
  assert.equal(P.blockedBy(m(['untested']), {}), 'Test this model first — under My model in Settings › AI providers')
  assert.equal(P.blockedBy(m(['images']), {}), null)
})

test('a finished run is sorted by the server\'s roll-up, not re-derived', () => {
  const r = run({
    verdict: 'not_ready', blocking: ['a'], warnings: [{ id: 'b', kind: 'recommended' }],
    rows: [row('a', 'failed', { seq: 1 }), row('b', 'passed', { seq: 2, tier: 'recommended' }), row('c', 'inconclusive', { seq: 3 })],
  })
  const s = C.sections(r)
  assert.deepEqual(s.block.map(x => x.id), ['a'])
  assert.deepEqual(s.warn.map(x => x.id), ['b'])
})

test('"Calls a tool" timing out blocks with "test again", never "fix" (E3)', () => {
  const v = C.verdictOf(run({
    verdict: 'not_ready', blocking: ['tool_call'], unconfirmed: ['tool_call'],
    rows: [row('tool_call', 'inconclusive', { title: 'Calls a tool' })],
  }), 23)
  assert.equal(v.body, 'Varic couldn’t confirm Calls a tool — your server didn’t answer in time. Test again — the model is loaded now, so the second run is usually faster.')
})

test('the line under the bar says when the server is loading the model, or nothing picked the test up', () => {
  assert.equal(C.currentLine(run({ state: 'running', note: 'Your server is loading the model…' }), 'Calls a tool'), 'Your server is loading the model…')
  assert.equal(C.currentLine(run({ state: 'running' }), 'Calls a tool'), 'Calls a tool…')
  assert.match(C.currentLine(run({ state: 'queued', queued_s: 61 }), undefined), /Nothing has picked up the test/)
  assert.equal(C.storedTestLine(run(), 'qwen3:8b', 23), 'Tested qwen3:8b')
})

test('a stopped run says it stopped, not that it tested', () => {
  assert.equal(C.metaLine(run({ state: 'cancelled', verdict: 'stopped' }), 'h:1', 8), 'Stopped after 8 s — qwen3:8b on h:1')
})

test('a start that answers after Cancel, close or a newer start is dropped, so its run is cancelled', () => {
  const gate = C.startGate()
  const first = gate.begin()
  gate.drop()  // Cancel / the wizard closed / the tab left, while the start was in flight
  assert.equal(gate.land(first), 'drop')
  assert.equal(gate.current(first), false)

  const a = gate.begin()
  const b = gate.begin()  // Test again before the first answered
  assert.equal(gate.land(a), 'drop')
  assert.equal(gate.land(b), 'follow')
  assert.equal(gate.current(b), true)
})

test('Stop pressed before the run id arrives stops that run once it lands; a new start forgets it', () => {
  const gate = C.startGate()
  const t = gate.begin()
  gate.stop()
  assert.equal(gate.land(t), 'stop')
  assert.equal(gate.land(gate.begin()), 'follow')
})

test('a test that could not reach the server never leaves the model reading as its older pass', () => {
  const stored = C.modelChip({ models: { m: { verdict: 'ready_with_warnings' } } }, 'm')
  assert.equal(stored.label, 'Ready, with warnings')
  const unreachable = run({ state: 'done', verdict: 'not_ready', rows: [row('reachable', 'failed', { seq: 1 })] })
  assert.deepEqual(C.afterRun(unreachable, stored), { label: 'Couldn’t reach it', tone: 'danger', usable: false })
  assert.equal(C.afterRun(run({ state: 'failed' }), stored).label, 'Couldn’t reach it')
  assert.equal(C.afterRun(run({ state: 'done', verdict: 'not_ready', rows: [] }), stored).label, 'Not ready')
  assert.equal(C.afterRun(run({ state: 'cancelled', verdict: 'stopped' }), stored), stored, 'a stopped test says nothing new')
  assert.equal(C.afterRun(run({ state: 'done', verdict: 'ready', rows: [] }), stored), stored)
})
