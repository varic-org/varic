// A chat buffer belongs to one project or workspace and one stream: a project switch never
// shows the last project's chat, a workspace chat never surfaces in a project, and the
// server naming a new chat moves its buffer without a reader ever finding it missing.
//
// Pure-logic tests in the frontend's `node --test test/` convention.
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
const out = mkdtempSync(join(tmpdir(), 'chat-buffers-test-'))
const load = async (src, name) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(readFileSync(join(here, src), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}
const B = await load('../src/pages/DevToolsPage/ChatTab/chatBuffers.ts', 'chatBuffers.mjs')
const { scopeKey } = await load('../src/services/devtoolsService/chatTypes.ts', 'chatTypes.mjs')

const A = scopeKey(1)
const P2 = scopeKey(2)
const WS = scopeKey({ workspaceId: 1 })
const buf = (scope, extra = {}) => ({
  scope, streamId: null, conversationId: 'c', messages: [{ role: 'user', content: 'hi' }],
  loading: false, toolStatus: null, trace: [], traceStartedAt: null, streamingProgress: 0,
  extracting: false, ticketDraft: null, abortController: null, extractAbortController: null, ...extra,
})

test("project A's buffer is never adopted in project B, live or finished", () => {
  const live = new Map([['new:1', buf(A, { loading: true, conversationId: null })]])
  assert.equal(B.findActiveBufferKey(live, P2, null), null)
  assert.equal(B.findActiveBufferKey(live, A, null), 'new:1')
  const done = new Map([['c1', buf(A)]])
  assert.equal(B.findActiveBufferKey(done, P2, null), null)
  assert.equal(B.findActiveBufferKey(done, A, null), 'c1')
})

test('a workspace buffer is never adopted in a project, nor a project one in the workspace', () => {
  const m = new Map([['w1', buf(WS, { loading: true })], ['p1', buf(A)]])
  assert.equal(B.findActiveBufferKey(m, A, null), 'p1')
  assert.equal(B.findActiveBufferKey(m, WS, null), 'w1')
  assert.equal(B.findActiveBufferKey(m, P2, null), null)
})

test('the newest live buffer wins; two finished ones are ambiguous; a dismissed one is skipped', () => {
  const m = new Map([['a', buf(A, { loading: true })], ['b', buf(A, { extracting: true })]])
  assert.equal(B.findActiveBufferKey(m, A, null), 'b')
  const two = new Map([['a', buf(A)], ['b', buf(A)]])
  assert.equal(B.findActiveBufferKey(two, A, null), null)
  two.get('a').dismissed = true
  assert.equal(B.findActiveBufferKey(two, A, null), 'b')
  assert.equal(B.findActiveBufferKey(two, A, 5), null, 'another stream')
})

test("New Chat dismisses only this view's finished buffers", () => {
  const mine = buf(A), live = buf(A, { loading: true }), other = buf(P2), ws = buf(WS)
  const m = new Map([['a', mine], ['l', live], ['o', other], ['w', ws]])
  B.dismissBuffers(m, A, null)
  assert.equal(mine.dismissed, true)
  assert.equal(live.dismissed, undefined, 'a live buffer keeps winning')
  assert.equal(other.dismissed, undefined)
  assert.equal(ws.dismissed, undefined)
})

test("a new send sweeps this view's dead provisionals only", () => {
  const dead = () => buf(A, { conversationId: null })
  const m = new Map([
    ['new:old', dead()], ['new:me', dead()], ['new:live', buf(A, { conversationId: null, loading: true })],
    ['new:p2', buf(P2, { conversationId: null })], ['new:ws', buf(WS, { conversationId: null })],
    ['c1', buf(A)],
  ])
  B.sweepProvisional(m, A, null, 'new:me')
  assert.deepEqual([...m.keys()], ['new:me', 'new:live', 'new:p2', 'new:ws', 'c1'])
})

test('rekey moves the same buffer under the new key, and the old key still finds it', () => {
  const b = buf(A, { conversationId: null, loading: true })
  const m = new Map([['new:1', b]])
  assert.equal(B.rekeyBuffer(m, 'new:1', 'c9'), true)
  assert.equal(m.get('c9'), b)
  assert.equal(m.has('new:1'), false)
  assert.equal(b.conversationId, 'c9')
  assert.equal(B.bufferAt(m, 'new:1'), b, 'a reader still on the provisional key never sees it vanish')
  assert.equal(B.bufferAt(m, 'c9'), b)
  assert.equal(B.findActiveBufferKey(m, A, null), 'c9', 'counted once')
  assert.equal(B.rekeyBuffer(m, 'c9', 'c9'), false, 'same id: nothing to publish')
  assert.equal(B.rekeyBuffer(m, 'new:gone', 'c1'), false)
  assert.equal(B.bufferAt(new Map(), 'new:1'), undefined, 'aliases are per Map')
})

// Retry answers the message already on screen (R137): the failed turn's error goes and no
// second user bubble is added, so a retried turn reads [user, answer], never
// [user, error, user, answer].
test('a retried turn reuses its user bubble and drops the error', () => {
  const user = { role: 'user', content: 'what does add do?' }
  const error = { role: 'error', content: 'upstream overloaded' }
  const answer = { role: 'assistant', content: '' }
  assert.deepEqual(B.turnMessages([user, error], [answer], true), [user, answer])
  assert.deepEqual(B.turnMessages([user, error], [user, answer], false), [user, error, user, answer])
  assert.deepEqual(B.turnMessages([user], [answer], true), [user, answer])
})
