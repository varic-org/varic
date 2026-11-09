// The board updates by itself while a ticket is queued or running: the scheduler behind it
// (boardLive.ts). Active → poll, terminal → stop, hidden → pause, never two requests at once.
//
// Pure-logic tests in the frontend's `node --test test/` convention: esbuild strips the
// types and node's built-in runner executes.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'board-live-test-'))
const file = join(out, 'boardLive.mjs')
writeFileSync(file, transformSync(
  readFileSync(join(here, '../src/pages/DevToolsPage/boardLive.ts'), 'utf8'), { loader: 'ts', format: 'esm' },
).code)
const { createPoller, hasActive, settled, sameRows, BOARD_POLL_MS } = await import(file)

// A clock the test advances by hand, and a tick the test settles by hand.
function rig() {
  let now = 0
  let seq = 0
  const due = new Map()
  const timers = {
    set: (fn, ms) => { due.set(++seq, { at: now + ms, fn }); return seq },
    clear: h => { due.delete(h) },
  }
  const advance = ms => {
    now += ms
    for (const [h, t] of [...due]) if (t.at <= now) { due.delete(h); t.fn() }
  }
  const calls = []
  const tick = () => new Promise((resolve, reject) => calls.push({ resolve, reject }))
  const flush = () => new Promise(r => setImmediate(r))
  return { timers, advance, calls, tick, flush, armed: () => due.size }
}

const t = (id, status) => ({ id, status })

test('queued and running are the active states; everything else is at rest', () => {
  assert.equal(hasActive([t('a', 'ready'), t('b', 'done'), t('c', 'blocked')]), false)
  assert.equal(hasActive([t('a', 'ready'), t('b', 'queued')]), true)
  assert.equal(hasActive([t('a', 'in_progress')]), true)
  assert.equal(hasActive([]), false)
})

test('a ticket settles when it leaves queued/running — done, blocked, or deleted', () => {
  const prev = [t('a', 'queued'), t('b', 'in_progress'), t('c', 'in_progress'), t('d', 'ready'), t('e', 'queued')]
  const next = [t('a', 'in_progress'), t('b', 'done'), t('c', 'blocked'), t('d', 'ready')]
  assert.deepEqual(settled(prev, next), ['b', 'c', 'e'])
  assert.deepEqual(settled(next, next), [])
})

test('an unchanged answer is recognised, so the board keeps the rows it has', () => {
  assert.equal(sameRows([t('a', 'queued')], [t('a', 'queued')]), true)
  assert.equal(sameRows([t('a', 'queued')], [t('a', 'in_progress')]), false)
})

test('active: asks once per interval, and only after the last answer came back', async () => {
  const r = rig()
  const p = createPoller(r.tick, BOARD_POLL_MS, r.timers)
  p.set(true)
  assert.equal(r.calls.length, 0)
  r.advance(BOARD_POLL_MS)
  assert.equal(r.calls.length, 1)
  // The request is slow: three intervals pass and nothing else is sent.
  r.advance(BOARD_POLL_MS * 3)
  assert.equal(r.calls.length, 1)
  assert.equal(r.armed(), 0)
  r.calls[0].resolve()
  await r.flush()
  r.advance(BOARD_POLL_MS)
  assert.equal(r.calls.length, 2)
})

test('a failed request does not end the polling', async () => {
  const r = rig()
  const p = createPoller(r.tick, BOARD_POLL_MS, r.timers)
  p.set(true)
  r.advance(BOARD_POLL_MS)
  r.calls[0].reject(new Error('offline'))
  await r.flush()
  r.advance(BOARD_POLL_MS)
  assert.equal(r.calls.length, 2)
})

test('terminal: nothing active stops it, in flight or not', async () => {
  const r = rig()
  const p = createPoller(r.tick, BOARD_POLL_MS, r.timers)
  p.set(true)
  r.advance(BOARD_POLL_MS)
  p.set(false)                       // the answer in flight will say everything finished
  r.calls[0].resolve()
  await r.flush()
  r.advance(BOARD_POLL_MS * 5)
  assert.equal(r.calls.length, 1)
  assert.equal(r.armed(), 0)

  p.set(true)
  p.set(false)                       // armed, then stopped before it fired
  r.advance(BOARD_POLL_MS * 5)
  assert.equal(r.calls.length, 1)
})

test('hidden: pauses; visible again: asks at once, then resumes the interval', async () => {
  const r = rig()
  const p = createPoller(r.tick, BOARD_POLL_MS, r.timers)
  p.set(true)
  r.advance(BOARD_POLL_MS - 1)
  p.set(false)                       // tab hidden
  r.advance(BOARD_POLL_MS * 10)
  assert.equal(r.calls.length, 0)
  p.set(true, true)                  // tab visible
  r.advance(0)
  assert.equal(r.calls.length, 1)
  r.calls[0].resolve()
  await r.flush()
  r.advance(BOARD_POLL_MS - 1)
  assert.equal(r.calls.length, 1)
  r.advance(1)
  assert.equal(r.calls.length, 2)
})

test('setting it on twice does not arm two timers, and never overlaps a request in flight', async () => {
  const r = rig()
  const p = createPoller(r.tick, BOARD_POLL_MS, r.timers)
  p.set(true)
  p.set(true)
  assert.equal(r.armed(), 1)
  r.advance(BOARD_POLL_MS)
  p.set(true, true)                  // visible again while the request is still out
  r.advance(BOARD_POLL_MS)
  assert.equal(r.calls.length, 1)
  r.calls[0].resolve()
  await r.flush()
  assert.equal(r.armed(), 1)
})

test('stop clears everything', () => {
  const r = rig()
  const p = createPoller(r.tick, BOARD_POLL_MS, r.timers)
  p.set(true)
  p.stop()
  r.advance(BOARD_POLL_MS * 3)
  assert.equal(r.calls.length, 0)
  assert.equal(r.armed(), 0)
})
