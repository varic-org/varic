// Setup's conversation, round 2 (2026-09-28 bughunt): what a person saw wrong on a real box.
//
//   · a question about reaching the network a machine sits on never recommends Allow
//   · answers and the result sit where they happened, not piled at the bottom
//   · the dock and the badge say the same thing about a question that is waiting
//   · a stream that hands over at its bound keeps following, so a pause reaches the open tab
//   · "I'll tell you how" is remembered by the server, so a reload does not ask again
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const require = createRequire(import.meta.url)
const { transformSync } = require('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'setup-order-'))
const TAB = join(here, '../src/pages/DevToolsPage/HowToRunTab')
const SVC = join(here, '../src/services/devtoolsService')
const ts = (dir, f) => transformSync(readFileSync(join(dir, f), 'utf8'), { loader: 'ts', format: 'esm' }).code

const posts = []
globalThis.__posts = posts
writeFileSync(join(outDir, 'axios_stub.mjs'),
  'export default { post: async (url, body, cfg) => { globalThis.__posts.push({ url, body, cfg }); return { data: {} } } }\n' +
  'export const csrfHeaders = () => ({})\n')
writeFileSync(join(outDir, 'react_stub.mjs'), 'export const useCallback = f => f\nexport const useMemo = f => f()\n')
writeFileSync(join(outDir, 'ui_stub.mjs'), 'export const toaster = { create() {} }\n')
writeFileSync(join(outDir, 'apiError_stub.mjs'), 'export async function responseDetail(res, fb) { return fb }\n')
writeFileSync(join(outDir, 'streamingApi_stub.mjs'), "export const apiBase = () => 'http://x'\n")
writeFileSync(join(outDir, 'setupFrameEnd.mjs'), ts(SVC, 'setupFrameEnd.ts'))
writeFileSync(join(outDir, 'setupApi.mjs'), ts(SVC, 'setupApi.ts')
  .replace(/(['"])\.\.\/axios\1/, "'./axios_stub.mjs'")
  .replace(/(['"])\.\.\/\.\.\/utils\/apiError\1/, "'./apiError_stub.mjs'")
  .replace(/(['"])\.\/streamingApi\1/, "'./streamingApi_stub.mjs'")
  .replace(/(['"])\.\/setupFrameEnd\1/, "'./setupFrameEnd.mjs'"))
const LEAVES = ['setupThread', 'setupAsks', 'setupCopy', 'unwatchedCopy', 'setupConversation', 'runRepoState', 'useSetupGates']
for (const m of LEAVES) {
  writeFileSync(join(outDir, `${m}.mjs`), ts(TAB, `${m}.ts`)
    .replace(new RegExp(`(['"])\\./(${LEAVES.join('|')})\\1`, 'g'), "'./$2.mjs'")
    .replace(/(['"])react\1/g, "'./react_stub.mjs'")
    .replace(/(['"])@varic\/ui\1/g, "'./ui_stub.mjs'"))
}

const { setupApi } = await import(join(outDir, 'setupApi.mjs'))
const T = await import(join(outDir, 'setupThread.mjs'))
const V = await import(join(outDir, 'setupConversation.mjs'))
const G = await import(join(outDir, 'useSetupGates.mjs'))
const R = await import(join(outDir, 'runRepoState.mjs'))
const C = await import(join(outDir, 'setupCopy.mjs'))

const ev = (event, extra = {}) => ({ kind: 'event', event, ...extra })
const gates = (status, thread = T.emptyThread(), streaming = false, serverRun = false) =>
  G.setupGates({ status: { supported: true, recipe: null, ...status }, thread, recipe: null, streaming, serverRun })

function fetchReturning(response) {
  const bodies = []
  globalThis.fetch = async (_url, init) => { bodies.push(JSON.parse(init.body)); return response() }
  return bodies
}

// ── The first-time choice ──────────────────────────────────────────────────────────────

// ── H1: the metadata ask ─────────────────────────────────────────────────────────────────

const INTERNAL = { id: 'ask-1', kind: 'permission', question: 'Let setup reach 10.0.0.5 (private address) from the box?',
  options: ['yes', 'no'], recommended: 'no', name: 'curl http://10.0.0.5/', why: 'this reaches 10.0.0.5, a private address' }

test('a permission the server recommends refusing is drawn with Don\'t recommended, and the reason beside it', () => {
  const t = T.applyFrame({ ...T.emptyThread(), phase: 'running' }, ev('needs_you', { ask: INTERNAL }))
  const [q] = V.pendingQuestions(t, null, false)
  assert.deepEqual(q.options.map(o => [o.label, o.recommended, o.evidence]),
    [['Allow', false, ''], ['Don’t, find another way', true, 'this reaches 10.0.0.5, a private address']])
})

// ── M2: in order ─────────────────────────────────────────────────────────────────────────

const Q = { id: 'ask-2', kind: 'question', question: 'Which port for the fake backend?', options: ['4001'], recommended: '4001' }

test('an answer sits where it was given, between what was said before and after it', () => {
  let t = { ...T.emptyThread(), phase: 'running', messages: [{ kind: 'you', text: 'fake the backend', at: 0 }] }
  t = T.applyFrame(t, ev('needs_you', { ask: Q }))
  t = T.answerThread(t, 'ask-2', '4001')
  t = T.applyFrame(t, ev('answered', { id: 'ask-2', value: '4001' }))
  t = T.applyFrame(t, ev('you_said', { text: 'what port did we pick?' }))
  assert.deepEqual(t.messages.map(m => [m.kind, m.text, m.answer ?? '']), [
    ['you', 'fake the backend', ''],
    ['answer', 'Which port for the fake backend?', '4001'],
    ['you', 'what port did we pick?', ''],
  ])
})

test('the result sits where the verdict came, so later talk and a new question go below it', () => {
  let t = { ...T.emptyThread(), phase: 'running', messages: [{ kind: 'you', text: 'go', at: 0 }] }
  t = T.applyFrame(t, ev('done', { frame: { kind: 'done', verified: true, runbook: '# run' } }))
  t = T.applyFrame(t, ev('you_said', { text: 'use port 4000' }))
  t = T.applyFrame(t, ev('needs_you', { ask: Q }))
  assert.deepEqual(t.messages.map(m => m.kind), ['you', 'verdict', 'you'])
  assert.equal(V.pendingQuestions(t, null, false).length, 1)
})

test('a reload puts answers and the verdict back in the same order', () => {
  const t = V.threadFromStatus({ supported: true, recipe: null, running: true, state: 'working', transcript: [
    { kind: 'you', text: 'fake the backend' },
    { kind: 'ask', ask: Q },
    { kind: 'answered', id: 'ask-2', value: '4001' },
    { kind: 'verdict', verified: true, partial: false, blocked_by: '', why_not_recorded: '', app_url: '' },
    { kind: 'state', state: 'done' },
    { kind: 'you', text: 'use 4000' },
  ], pending_asks: [] })
  assert.deepEqual(t.messages.map(m => m.kind), ['you', 'answer', 'verdict', 'you'])
})

// ── M3: one status ───────────────────────────────────────────────────────────────────────

test('while a question waits, the dock says so in the badge\'s words, not a step count', () => {
  const asking = T.applyFrame({ ...T.emptyThread(), phase: 'running', plannedSteps: 6,
    steps: [{ id: 'a', state: 'ok' }] }, ev('needs_you', { ask: Q }))
  assert.equal(V.dockLine(asking, 60), 'Waiting for your answer')
  assert.equal(V.statusBadge(asking, true).label, V.dockLine(asking, 60))
  assert.match(V.dockLine({ ...T.emptyThread(), phase: 'running', plannedSteps: 6, steps: [{ id: 'a', state: 'ok' }] }, 60), /step 1 of 6/)
})

// ── M6: the open tab hears the pause ─────────────────────────────────────────────────────

test('a stream that hands over at its bound keeps following, and the pause reaches the tab', async () => {
  const replies = [
    'data: {"kind":"event","event":"said","text":"Waiting."}\n\ndata: {"kind":"event","event":"follow","body":{"follow":true,"work_id":6,"since":1}}\n\n',
    'data: {"kind":"event","event":"paused"}\n\ndata: {"kind":"done","paused":true,"detail":"Paused. Send a message to continue."}\n\n',
  ]
  const bodies = fetchReturning(() => new Response(replies.shift(), { status: 200 }))
  const seen = await new Promise(done => {
    const s = { opened: 0, frames: [], end: null }
    setupApi.talk(1, { say: 'go' }, f => s.frames.push(f.event), f => { s.end = f; done(s) }, d => { s.end = d; done(s) }, () => {},
      { onOpen: () => { s.opened += 1 } })
  })
  assert.equal(seen.opened, 1, 'a hand-over is the same stream, not a new run')
  assert.deepEqual(bodies[1], { follow: true, work_id: 6, since: 1 })
  assert.deepEqual(seen.frames, ['said', 'paused'])
  assert.equal(seen.end.paused, true)
  const t = T.applyFrame({ ...T.emptyThread(), phase: 'needs-you' }, seen.end)
  assert.deepEqual(V.statusBadge(t, false), { label: 'Paused', tone: 'neutral' })
  assert.doesNotMatch(V.pausedLine(false), /kept/, 'the box is torn down on a pause')
  assert.notEqual(V.composerPlaceholder(t, { live: false, questionOpen: false, knows: true }), V.RUNNING_PLACEHOLDER)
})

// ── M1: the choice is remembered ─────────────────────────────────────────────────────────

test('"I\'ll tell you how" is posted to the server, and a reload goes straight back to the brief', async () => {
  posts.length = 0
  await setupApi.chooseTell(7)
  assert.deepEqual(posts.map(p => [p.url, p.body, p.cfg.params.project_id]), [['/api/devtools/setup/capture/', { mode: 'tell' }, 7]])
  const g = gates({ first_time: false, mode: 'tell' })
  assert.equal(g.chooser, false)
  assert.equal(g.awaitingBrief, true)
  assert.equal(gates({ first_time: false, mode: 'tell', running: true }, T.emptyThread(), false, true).awaitingBrief, false)
})

test('a reload after the person spoke again judges the attempt now going, not the last one', () => {
  const t = V.threadFromStatus({ supported: true, recipe: null, running: true, state: 'working', transcript: [
    { kind: 'you', text: 'go' },
    { kind: 'verdict', verified: true, partial: false, blocked_by: '', why_not_recorded: '', app_url: 'http://localhost:4000' },
    { kind: 'state', state: 'done' },
    { kind: 'you', text: 'what port did we pick?' },
  ], pending_asks: [] })
  assert.equal(t.verified, false, 'no "It completed" under a run that is still going')
  assert.deepEqual(t.messages.map(m => m.kind), ['you', 'verdict', 'you'], 'the old result keeps its place in history')
})

test('a question held open inside a command is "waiting for your answer" after a reload, not "Setting up"', () => {
  const t = V.threadFromStatus({ supported: true, recipe: null, running: true, state: 'working',
    transcript: [{ kind: 'you', text: 'curl it' }, { kind: 'ask', ask: INTERNAL }], pending_asks: [INTERNAL] })
  assert.equal(t.phase, 'needs-you')
  assert.equal(V.statusBadge(t, true).label, 'Waiting for your answer')
  assert.equal(V.dockLine(t, 3), 'Waiting for your answer')
})

// ── The turn is over: nothing spins while the session stays open for a follow-up ──────────

const BLOCKED_OPEN = { supported: true, recipe: null, running: true, sandboxed: true, state: 'done',
  transcript: [
    { kind: 'you', text: 'go' },
    { kind: 'said', text: 'Let me stop the server and document the complete setup status:' },
    { kind: 'verdict', verified: false, partial: false, blocked_by: 'Code error: SignedIn is not exported', why_not_recorded: '', app_url: '' },
    { kind: 'state', state: 'done' },
  ], pending_asks: [] }

test('a blocked verdict with the session still open: no spinner, no "Setting up", no step count', () => {
  const t = V.threadFromStatus(BLOCKED_OPEN)
  assert.equal(V.turnActive(t, true), false)
  assert.deepEqual(V.statusBadge(t, true), { label: 'Blocked — needs you', tone: 'warning' })
  assert.doesNotMatch(V.dockLine(t, 60), /step|working|Setting up/)
  assert.equal(V.composerPlaceholder(t, { live: true, questionOpen: false, knows: false }), V.CHANGES_PLACEHOLDER)
  const bar = R.runRepoState(BLOCKED_OPEN, T.emptyThread())
  assert.notEqual(bar.glyph, 'spinner')
  assert.equal(bar.kind, 'blocked')
})

test('a done verdict with the session open reads "Done"; a failed one never does', () => {
  const done = V.threadFromStatus({ ...BLOCKED_OPEN, transcript: [{ kind: 'you', text: 'go' },
    { kind: 'verdict', verified: true, partial: false, blocked_by: '', why_not_recorded: '', app_url: '' },
    { kind: 'state', state: 'done' }] })
  assert.deepEqual(V.statusBadge(done, true), { label: 'Done', tone: 'neutral' })
  // R865: verified closes itself; nothing on the dock asks the person for anything more.
  assert.equal(V.dockLine(done, 60), 'Done. Saving the result…')
  // Once the save settles the line says how: saved, or refused with the reason below.
  assert.equal(V.dockLine({ ...done, stored: true }, 60), 'Done. Saved with the project')
  assert.equal(V.dockLine({ ...done, whyNotRecorded: 'it carries a secret' }, 60), 'Done, but not saved. See why below')
  assert.notEqual(R.runRepoState({ ...BLOCKED_OPEN, transcript: [] }, T.emptyThread()).glyph, 'spinner')
  const failed = T.applyFrame({ ...T.emptyThread(), phase: 'running', plannedSteps: 3 }, { kind: 'done', verified: false })
  assert.deepEqual(V.statusBadge(failed, true), { label: 'Not finished — needs you', tone: 'warning' })
  assert.doesNotMatch(V.dockLine(failed, 60), /step|Done/)
})

test('while the agent is taking a turn it spins and says "Setting up"', () => {
  const t = V.threadFromStatus({ ...BLOCKED_OPEN, state: 'working',
    transcript: [...BLOCKED_OPEN.transcript, { kind: 'you', text: 'I fixed it, try again' }] })
  assert.equal(V.turnActive(t, true), true)
  assert.equal(V.statusBadge(t, true).label, 'Setting up')
  assert.equal(R.runRepoState({ ...BLOCKED_OPEN, state: 'working', transcript: [] }, T.emptyThread()).glyph, 'spinner')
})

test('a turn that ended with no verdict at all (a question asked in prose) is never "Done"', () => {
  const t = V.threadFromStatus({ ...BLOCKED_OPEN, transcript: [{ kind: 'you', text: 'go' },
    { kind: 'said', text: 'Should I add a Flask server, or something else?' },
    { kind: 'state', state: 'done' }] })
  assert.equal(V.turnActive(t, true), false)
  assert.deepEqual(V.statusBadge(t, true), { label: 'Not finished — needs you', tone: 'warning' })
  assert.doesNotMatch(V.dockLine(t, 60), /Done/)
})
