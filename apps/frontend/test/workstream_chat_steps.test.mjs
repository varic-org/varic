// A chat-built workstream's header and Ship bar: which steps still stand, what they changed in
// all, what the chat has cost, and where a revert or ship under way stands.
//
// Run: node --test apps/frontend/test/workstream_chat_steps.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { loadTs } from '../test-support/ts_bundle.mjs'

const { liveSteps, changeTotals, usageTotals, usageLine, unshipped, tipOf, shipBar, waitFor } = await loadTs('../src/pages/DevToolsPage/WorkstreamChat/steps.ts')

const file = (path, additions = 1, deletions = 0) => ({ path, binary: false, additions, deletions })
const step = (id, files, more = {}) => ({ id, source: 'ui', status: 'done',
  checkpoint: { before: 'a', after: 'b', files, additions: files.reduce((n, f) => n + f.additions, 0),
    deletions: files.reduce((n, f) => n + f.deletions, 0), ...more.checkpoint }, usage: more.usage })

test('a step stands unless it was reverted, is itself a revert, or changed nothing', () => {
  const turns = [
    step(1, [file('a.ts')]),
    step(2, [file('b.ts')], { checkpoint: { reverted_by: 3 } }),
    { ...step(3, [file('b.ts', 0, 1)], { checkpoint: { reverts: 2 } }), source: 'revert' },
    { id: 4, source: 'ui', status: 'done', checkpoint: {} },
    { id: 5, source: 'ui', status: 'running' },
  ]
  assert.deepEqual(liveSteps(turns).map(t => t.id), [1])
})

test('totals count each file once and sum the lines of the steps that stand', () => {
  const turns = [
    step(1, [file('a.ts', 10, 2), file('b.ts', 3, 0)]),
    step(2, [file('a.ts', 1, 1)]),
    step(3, [file('c.ts', 50, 50)], { checkpoint: { reverted_by: 4 } }),
  ]
  assert.deepEqual(changeTotals(turns), { steps: 2, files: 2, additions: 14, deletions: 3 })
})

test('the chat total sums tokens and cost over every reply, reverted or not', () => {
  const turns = [
    step(1, [file('a.ts')], { usage: { input: 1200, output: 300, cost: 0.02 } }),
    step(2, [file('a.ts')], { usage: { input: 800, output: 200, cost: 0.011 }, checkpoint: { reverted_by: 3 } }),
    { id: 3, source: 'revert', status: 'done', checkpoint: { reverts: 2 } },
  ]
  const total = usageTotals(turns)
  assert.equal(total.input, 2000)
  assert.equal(total.output, 500)
  assert.ok(Math.abs(total.cost - 0.031) < 1e-9)
  assert.equal(usageLine(total), '2.0k in · 500 out · $0.03')
  assert.equal(usageLine({ input: 0, output: 0, cost: 0 }), '')
  assert.equal(usageLine({ input: 900, output: 10, cost: 0 }), '900 in · 10 out')
})

test('only what came after the last ship is left to ship, an undo of a shipped step included', () => {
  const at = (id, after, more = {}) => step(id, [file('a.ts')], { checkpoint: { after, ...more } })
  const turns = [
    at(1, 's1'),
    at(2, 's2', { reverted_by: 5 }),
    at(3, 's3', { reverted_by: 4 }),
    { ...at(4, 's4', { reverts: 3 }), source: 'revert' },
    { ...at(5, 's5', { reverts: 2 }), source: 'revert' },
    { id: 6, source: 'ui', status: 'done', checkpoint: {} },
    at(7, 's7'),
  ]
  assert.deepEqual(unshipped(turns).map(t => t.id), [1, 7])
  assert.deepEqual(unshipped(turns, 's2').map(t => t.id), [5, 7])
  assert.deepEqual(unshipped(turns, 's5').map(t => t.id), [7])
  assert.deepEqual(unshipped(turns, 's7'), [])
  assert.deepEqual(unshipped(turns, 'gone').map(t => t.id), [1, 7])
  assert.equal(tipOf(turns), 's7')
  assert.equal(tipOf([{ id: 1, source: 'ui', checkpoint: {} }]), '')
})

test('the Ship bar follows the workstream: steps to ship, an operation under way, then its outcome', () => {
  const at = (id, after) => step(id, [file('a.ts')], { checkpoint: { after } })
  const turns = [at(1, 's1'), at(2, 's2')]
  const build = { shipped: null, busy: null, error: '' }
  assert.deepEqual(shipBar(build, turns), { busy: null, steps: 2, done: false, error: '' })
  assert.equal(shipBar(build, turns, 'ship').busy, 'ship', 'asked for, not reported yet: already in progress')
  assert.equal(shipBar({ ...build, busy: 'revert' }, turns, 'ship').busy, 'revert', 'what the workstream reports wins')
  const shipped = { sha: 's2', at: '2026-12-20T10:00:00Z', pr_url: '' }
  assert.deepEqual(shipBar({ ...build, shipped }, turns), { busy: null, steps: 0, done: true, error: '' })
  assert.equal(shipBar({ ...build, busy: 'ship' }, turns).done, false, 'no success before the ship ends')
  assert.equal(shipBar({ ...build, error: 'The push was refused.' }, turns).error, 'The push was refused.')
  assert.equal(shipBar({ ...build, busy: 'ship', error: 'The push was refused.' }, turns).error, '', 'an old failure is not said over a new try')
  assert.equal(shipBar({ ...build, error: 'The push was refused.' }, turns, 'ship').error, '')
})

test('a revert or ship waits for the one under way, and for a running reply', () => {
  assert.equal(waitFor(false, null), '')
  assert.equal(waitFor(true, null), 'Wait for the running reply to finish')
  assert.equal(waitFor(true, 'revert'), 'Wait for the revert to finish')
  assert.equal(waitFor(false, 'ship'), 'Wait for shipping to finish')
})
