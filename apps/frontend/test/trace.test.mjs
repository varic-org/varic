// Pure-logic tests for ChatTab/trace.ts (the trace weaving model), runnable
// without a frontend test framework: esbuild strips the types (trace.ts's only
// import is type-only, so the transpiled module is self-contained) and node's
// built-in runner executes — the desktop app's `node --test test/` convention.
//
// Run: npm test -w apps/frontend  (or: node --test apps/frontend/test/)
//
// The load-bearing case is F4's out-of-order pairing: the SDK dispatches
// control requests as separate tasks, so a result may arrive after ANOTHER
// tool's start — the `tool` hint on result frames must route the outcome to
// its own row, never the most recent one.

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const src = readFileSync(join(here, '../src/pages/DevToolsPage/ChatTab/trace.ts'), 'utf8')
const out = join(mkdtempSync(join(tmpdir(), 'trace-test-')), 'trace.mjs')
writeFileSync(out, transformSync(src, { loader: 'ts', format: 'esm' }).code)
const { weaveStatus, weaveNarration, splitForRender, attachTrace, traceStepCount } = await import(out)

const step = (events, i) => {
  const e = events[i]
  assert.equal(e.t, 'step', `event ${i} is a step`)
  return e
}

test('serial start+result pair into ONE resolved step', () => {
  let ev = []
  ev = weaveStatus(ev, 'Searching for "x"...')
  ev = weaveStatus(ev, 'Found 2 matches (0.1s)', { kind: 'result', detail: 'a.py:1: x', tool: 'grep_code' })
  assert.equal(ev.length, 1)
  const s = step(ev, 0)
  assert.equal(s.label, 'Searching for "x"...')
  assert.equal(s.resolvedLabel, 'Found 2 matches (0.1s)')
  assert.equal(s.detail, 'a.py:1: x')
  assert.equal(s.state, 'done')
})

test('out-of-order results pair by tool hint, not recency (F4)', () => {
  // Parallel dispatch order: start read, start grep, THEN read's result.
  let ev = []
  ev = weaveStatus(ev, 'Reading a.py...')
  ev = weaveStatus(ev, 'Searching for "x"...')
  ev = weaveStatus(ev, 'Read a.py (3 lines)', { kind: 'result', detail: 'a.py — read fully (3 lines).', tool: 'read_file' })
  ev = weaveStatus(ev, 'Found 1 match (0.2s)', { kind: 'result', detail: 'a.py:1: x', tool: 'grep_code' })
  assert.equal(ev.length, 2)
  const read = step(ev, 0)
  assert.equal(read.label, 'Reading a.py...')
  assert.equal(read.resolvedLabel, 'Read a.py (3 lines)')      // NOT the grep outcome
  assert.equal(read.detail, 'a.py — read fully (3 lines).')
  const grep = step(ev, 1)
  assert.equal(grep.resolvedLabel, 'Found 1 match (0.2s)')
  assert.equal(grep.detail, 'a.py:1: x')
})

test('a result without a tool hint falls back to the most recent running step', () => {
  let ev = []
  ev = weaveStatus(ev, 'Searching for "x"...')
  ev = weaveStatus(ev, 'Found 1 match (0.2s)', { kind: 'result' })
  assert.equal(step(ev, 0).resolvedLabel, 'Found 1 match (0.2s)')
})

test('a tool hint never reaches back across a round boundary', () => {
  // Round 1's grep never got its result; round 2's grep result must not
  // resolve the stale row from round 1.
  let ev = []
  ev = weaveStatus(ev, 'Searching for "old"...')
  ev = weaveNarration(ev, 'round one text', true)
  ev = weaveStatus(ev, 'Searching for "new"...')
  ev = weaveStatus(ev, 'Found 5 matches (0.1s)', { kind: 'result', tool: 'grep_code' })
  assert.equal(step(ev, 0).resolvedLabel, undefined)           // stale row stays unresolved
  assert.equal(step(ev, 2).resolvedLabel, 'Found 5 matches (0.1s)')
})

test('split promotes the final round only when nothing follows it (F6)', () => {
  // Turn ends ON a tool call (empty final round): [delta r1, start, result] —
  // promoting r1 would put the steps ABOVE text that happened before them.
  let ev = []
  ev = weaveNarration(ev, 'Let me check the file', true)
  ev = weaveStatus(ev, 'Reading a.py...')
  ev = weaveStatus(ev, 'Read a.py (3 lines)', { kind: 'result', tool: 'read_file' })
  const trace = { events: ev }
  const { bubble, events } = splitForRender('Let me check the file', trace)
  assert.equal(bubble, 'Let me check the file')                // full text in the bubble
  // Zero-jitter contract: the fallback KEEPS every trace block in
  // place — narrations are never yanked out of the middle at the done moment
  // (a rare, clamped duplication is the accepted price).
  assert.deepEqual(events, ev)
  assert.equal(traceStepCount(events), 1)
})

test('split promotes the final round when it IS the terminal act — byte-exact, no loss', () => {
  let ev = []
  ev = weaveNarration(ev, 'Let me look', true)
  ev = weaveStatus(ev, 'Reading a.py...')
  ev = weaveStatus(ev, 'Read a.py (3 lines)', { kind: 'result', tool: 'read_file' })
  ev = weaveNarration(ev, 'It has three lines', true)
  const content = 'Let me look\n\nIt has three lines'
  const { bubble, events } = splitForRender(content, { events: ev })
  assert.equal(bubble, 'It has three lines')
  const narr = events.filter(e => e.t === 'narration').map(e => e.text)
  assert.deepEqual(narr, ['Let me look'])
  // No text loss: trace narrations + bubble rebuild the content exactly.
  assert.equal([...narr, bubble].join('\n\n'), content)
})

test('stop settles the running step as stopped — not done, not failed (F5)', () => {
  let ev = []
  ev = weaveStatus(ev, 'Searching for "x"...')
  const msg = attachTrace({ role: 'assistant', content: '' }, ev, { startedAt: null, stopped: true })
  assert.equal(step(msg.trace.events, 0).state, 'stopped')
})

test('a stop before any step still marks the turn stopped', () => {
  const msg = attachTrace({ role: 'assistant', content: '' }, [], { startedAt: null, stopped: true })
  assert.equal(msg.trace.stopped, true)
  assert.deepEqual(msg.trace.events, [])
  const done = attachTrace({ role: 'assistant', content: 'hi' }, [], { startedAt: null })
  assert.equal(done.trace.stopped, undefined)
})

test('error settles the running step as failed', () => {
  let ev = []
  ev = weaveStatus(ev, 'Reading a.py...')
  const msg = attachTrace({ role: 'error', content: 'boom' }, ev, { startedAt: null, failed: true })
  assert.equal(step(msg.trace.events, 0).state, 'failed')
  assert.equal(msg.trace.failed, true)
})

test('a first round that opens on blank lines is promoted, not drawn twice', () => {
  let ev = []
  ev = weaveStatus(ev, 'Reading a.py...')
  ev = weaveStatus(ev, 'Read a.py (3 lines)', { kind: 'result', tool: 'read_file' })
  ev = weaveNarration(ev, '\n\n# Login Plan', true)
  const { bubble, events } = splitForRender('\n\n# Login Plan', { events: ev })
  assert.equal(bubble, '\n\n# Login Plan')
  assert.equal(events.filter(e => e.t === 'narration').length, 0)
})

test('cloud deltas coalesce into one narration; local rounds split', () => {
  let cloud = []
  cloud = weaveNarration(cloud, 'Hel', false)
  cloud = weaveNarration(cloud, 'lo\n\nthere', false)
  assert.equal(cloud.length, 1)
  assert.equal(cloud[0].text, 'Hello\n\nthere')
  let local = []
  local = weaveNarration(local, 'round one', true)
  local = weaveNarration(local, '\n\nround two', true)
  assert.deepEqual(local.map(e => e.text), ['round one', 'round two'])
})
