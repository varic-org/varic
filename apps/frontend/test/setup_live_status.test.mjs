// Setup's live status, always on screen (R733), and the model setup runs on (R732): the dock's
// segments, the status reply, the 202 that carries it, and when the setup model may change.
// The real leaves, bundled by esbuild — not a source assertion.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { build } = createRequire(import.meta.url)('esbuild')
const TAB = join(here, '../src/pages/DevToolsPage/HowToRunTab')
const SVC = join(here, '../src/services/devtoolsService')
const out = join(mkdtempSync(join(tmpdir(), 'setup-live-')), 'bundle.cjs')

await build({
  stdin: {
    contents: `
      export * as L from '${TAB}/setupLive'
      export * as C from '${TAB}/setupCopy'
      export { setupApi } from '${SVC}/setupApi'
      export { emptyThread } from '${TAB}/setupThread'
      export { threadFromStatus, pendingQuestions } from '${TAB}/setupConversation'
      export { foldOf } from '${TAB}/setupAsks'
      export { setupGates } from '${TAB}/useSetupGates'
    `,
    resolveDir: here,
    loader: 'ts',
  },
  bundle: true,
  format: 'cjs',
  platform: 'node',
  outfile: out,
  logLevel: 'silent',
  plugins: [{
    name: 'stubs',
    setup(b) {
      const stub = { '../axios': 'export default { post: async (u, body) => { (globalThis.__posts ||= []).push(body); return { data: {} } } }; export const csrfHeaders = () => ({})',
        '../../utils/apiError': 'export async function responseDetail(r, f) { return f }',
        './streamingApi': "export const apiBase = () => 'http://x'" }
      b.onResolve({ filter: /^(\.\.\/axios|\.\.\/\.\.\/utils\/apiError|\.\/streamingApi)$/ }, a => ({ path: a.path, namespace: 'stub' }))
      b.onLoad({ filter: /.*/, namespace: 'stub' }, a => ({ contents: stub[a.path], loader: 'js' }))
    },
  }],
})
const mod = createRequire(import.meta.url)(out)
const { L, C, setupApi, emptyThread, threadFromStatus, pendingQuestions, foldOf } = mod

const SNAP = { state: 'working', command: 'npm install', command_s: 12, done: 2, failed: 1, last_failed: 'npm test',
  questions: 1, elapsed_s: 370, left_s: 540, at: 100 }
const words = segs => segs.map(s => s.text)

// ── The dock's line ────────────────────────────────────────────────────────────────────

test('a running setup reads state, command, tally, questions, elapsed and time left', () => {
  assert.deepEqual(words(L.dockSegments(SNAP)),
    ['Running', 'npm install', '2 done', '1 failed', '1 question open', '6m 10s', '9m 00s left'])
  const segs = L.dockSegments(SNAP)
  assert.equal(segs.find(s => s.key === 'command').mono, true)
  assert.equal(segs.find(s => s.key === 'failed').tone, 'danger')
  assert.equal(segs.find(s => s.key === 'failed').sep, ',\u00a0')
  assert.equal(segs.find(s => s.key === 'command').sep, '\u00a0· ', 'a flex item drops a plain leading space')
})

test('zero failed, zero questions and a missing budget are left out; no command reads Thinking', () => {
  const segs = L.dockSegments({ ...SNAP, command: '', failed: 0, questions: 0, left_s: null })
  assert.deepEqual(words(segs), ['Running', 'Thinking', '2 done', '6m 10s'])
})

test('waiting names the wait, under two minutes left warns, and at the limit it is out of time', () => {
  const waiting = L.dockSegments({ ...SNAP, state: 'waiting_for_you', command: '', left_s: 90 })
  assert.equal(waiting[0].text, 'Waiting for your answer')
  assert.equal(waiting.find(s => s.key === 'command'), undefined)
  assert.equal(waiting.find(s => s.key === 'left').tone, 'warning')
  assert.equal(L.dockSegments({ ...SNAP, left_s: 0 }).at(-1).text, 'Out of time')
})

test('a long command is cut for the line and kept whole in its title', () => {
  const long = 'docker compose -f docker-compose.dev.yml up --build --remove-orphans web'
  const seg = L.dockSegments({ ...SNAP, command: long }).find(s => s.key === 'command')
  assert.ok(seg.text.length <= 41)
  assert.equal(seg.title, long)
})

test('the snapshot ticks on from when it arrived, only while it works', () => {
  assert.deepEqual(L.liveNow(SNAP, 1_000, 6_000), { ...SNAP, elapsed_s: 375, command_s: 17, left_s: 535 })
  const waiting = { ...SNAP, state: 'waiting_for_you' }
  assert.equal(L.liveNow(waiting, 1_000, 6_000).left_s, 540, 'time waiting on you is not spent')
  assert.equal(L.liveNow(waiting, 1_000, 6_000).elapsed_s, 375)
})

test('the newer of the stream\'s and the poll\'s snapshot wins', () => {
  assert.equal(L.newerLive({ ...SNAP, at: 5 }, { ...SNAP, at: 9 }).at, 9)
  assert.equal(L.newerLive(null, { ...SNAP, at: 9 }).at, 9)
  assert.equal(L.newerLive({ ...SNAP, at: 9 }, {}).at, 9)
  assert.equal(L.newerLive(null, {}), null)
})

test('the announcement changes with the state, the step and the questions, never the clock', () => {
  assert.equal(L.liveAnnouncement(SNAP), 'Running. Step 4: npm install. 1 question open.')
  assert.equal(L.liveAnnouncement(L.liveNow(SNAP, 0, 9_000)), L.liveAnnouncement(SNAP))
  assert.equal(L.liveAnnouncement({ ...SNAP, command: '', questions: 0 }), 'Running.')
})

// ── The status reply ───────────────────────────────────────────────────────────────────

test('the reply reads like the server writes it', () => {
  assert.equal(C.statusReply(SNAP),
    'Running for 6m 10s, 9m 00s left.\nNow: running `npm install`.\n2 done, 1 failed — last failed: `npm test`.\n1 question waiting for you.')
  assert.equal(C.statusReply({ ...SNAP, command: '', failed: 0, questions: 0 }),
    'Running for 6m 10s, 9m 00s left.\nNow: thinking.\n2 done, 0 failed.\nNo questions open.')
})

test('a 202 carrying a status reply is handed to the page, and nothing streams', async () => {
  const reply = 'Running for 6m 10s, 9m 00s left.'
  globalThis.fetch = async () => new Response(JSON.stringify({ status_reply: reply }), { status: 202 })
  const got = await new Promise((done, fail) => {
    setupApi.talk(1, { say: 'status' }, () => fail('framed'), () => fail('done'), fail, () => fail('queued'),
      { onReplied: done, onDelivered: () => fail('delivered') })
  })
  assert.equal(got, reply)
})

test('every message says this client renders a status reply', async () => {
  let sent
  globalThis.fetch = async (_u, init) => { sent = JSON.parse(init.body); return new Response(JSON.stringify({ delivered: true }), { status: 202 }) }
  await new Promise(done => setupApi.talk(1, { say: 'hi' }, () => {}, () => {}, done, () => {}, { onDelivered: done }))
  assert.equal(sent.replies, true)
  assert.equal(sent.say, 'hi')
})

test('the desktop proxies that 202 as a raw line under a 200, and it is read the same', async () => {
  globalThis.fetch = async () => new Response(JSON.stringify({ status_reply: 'Nothing is running.' }) + '\n', { status: 200 })
  const got = await new Promise((done, fail) => {
    setupApi.talk(1, { say: 'status' }, () => fail('framed'), () => fail('done'), fail, () => fail('queued'), { onReplied: done })
  })
  assert.equal(got, 'Nothing is running.')
})

test('the reply lands in the thread after the message it answers, which stops being pending', () => {
  const t = { ...emptyThread(), phase: 'running', messages: [{ kind: 'you', text: 'status', at: 0, pending: true }] }
  const next = L.repliedThread(t, 'Nothing is running.')
  assert.deepEqual(next.messages.map(m => [m.kind, m.text, Boolean(m.pending)]),
    [['you', 'status', false], ['said', 'Nothing is running.', false]])
  assert.equal(next.phase, 'running', 'a status question does not move the run')
})

test('a reload draws the kept exchange as the question and its reply', () => {
  const t = threadFromStatus({ running: false, state: 'idle', transcript: [{ kind: 'status', asked: 'status?', text: 'Nothing is running.' }] })
  assert.deepEqual(t.messages.map(m => [m.kind, m.text]), [['you', 'status?'], ['said', 'Nothing is running.']])
})

// ── The setup model ────────────────────────────────────────────────────────────────────

test('the setup model changes only when nothing is running, waiting or stopping', () => {
  for (const s of ['working', 'waiting_for_you']) assert.equal(L.modelLocked({ live: true, state: s, stopping: false }), true, s)
  assert.equal(L.modelLocked({ live: true, state: 'done', stopping: true }), true, 'stopping')
  assert.equal(L.modelLocked({ live: true, state: 'done', stopping: false }), false, 'a turn that ended')
  for (const s of ['idle', 'paused', 'stopped', '']) assert.equal(L.modelLocked({ live: false, state: s, stopping: false }), false, s)
  assert.equal(L.modelLocked({ live: true, state: '', stopping: false }), true, 'live with no state yet is running')
})

test('a pick is saved through the capture path', async () => {
  globalThis.__posts = []
  await setupApi.setSetupModel(3, 'claude-opus-4-8')
  assert.deepEqual(globalThis.__posts, [{ setup_model: 'claude-opus-4-8' }])
})

test('with a pick, the gate is the pick\'s, not the project\'s AI', () => {
  const projectGate = { title: 'Connect OpenAI', line: 'Connect OpenAI first.', server: false }
  assert.equal(L.setupModelGate({ picked: 'claude-opus-4-8', missing: '' }, projectGate), null)
  assert.deepEqual(L.setupModelGate({ picked: 'gpt-5.6-terra', missing: 'OpenAI is not connected.' }, null),
    { title: '', line: 'OpenAI is not connected.', server: false })
  assert.equal(L.setupModelGate({ picked: '', missing: '' }, projectGate), projectGate)
  assert.equal(L.setupModelGate(undefined, projectGate), projectGate)
})

test('the picker says what it will use, and when it applies', () => {
  assert.equal(L.modelAnnounce('Opus 4.8', false), 'Setup will use Opus 4.8.')
  assert.equal(L.modelAnnounce('Opus 4.8', true), 'Setup will use Opus 4.8 from the next run.')
  assert.equal(L.modelFailed('Sonnet 4.6'), 'Couldn’t change setup’s model. It still uses Sonnet 4.6.')
  assert.equal(L.modelFailed(''), 'Couldn’t change setup’s model.', 'nothing to fall back on is not a project default')
  assert.equal(L.PROJECT_AI, undefined, 'there is no project default to name')
  assert.equal(L.modelFailed('Sonnet 4.6', 'Setup cannot run on that model here. Pick one from the list.'),
    'Setup cannot run on that model here. Pick one from the list. It still uses Sonnet 4.6.')
})

test('the picker shows the save in flight, then whatever the server says, another tab\'s pick too', () => {
  assert.equal(L.shownModel(null, 'a'), 'a')
  assert.equal(L.shownModel({ to: 'b', from: 'a' }, 'a'), 'b', 'saving: the new pick')
  assert.equal(L.shownModel({ to: 'b', from: 'a' }, 'b'), 'b', 'saved')
  assert.equal(L.shownModel({ to: 'b', from: 'a' }, 'c'), 'c', 'another tab picked since')
})

test('a provider setup cannot run on here is blocked in the picker, by name', () => {
  const blocked = L.notRunnable(['anthropic', 'openai'])
  assert.equal(blocked.anthropic, undefined)
  assert.match(blocked.openrouter.blocked, /OpenRouter/)
  assert.equal(blocked.openrouter.label, '')
})

test('a status reply in this tab keeps the first-time choice (R733)', () => {
  const { L, emptyThread, setupGates } = mod
  const sent = { ...emptyThread(), messages: [{ kind: 'you', text: 'status?', at: 0, pending: true }] }
  const thread = L.repliedThread(sent, 'Nothing is running.')
  assert.equal(thread.messages.length, 2)
  const g = setupGates({ status: { supported: true, recipe: null, first_time: true }, thread, recipe: null, streaming: false, serverRun: false })
  assert.equal(g.chooser, true)
})

// ── Fix round F8: runtime installs, said as they happen ───────────────────────────────────

test('before any row, a runtime install is the line, not "Reading the repo…"', () => {
  const t = emptyThread()
  assert.equal(C.scanPhaseLine(t, 'Installing Ruby 3.1.4 (compiling, can take ~5 min)'),
    'Installing Ruby 3.1.4 (compiling, can take ~5 min)…')
  assert.equal(C.scanPhaseLine(t), 'Reading the repo…')
})

test('the runtime card\'s no says the run stops; every other card keeps its own', () => {
  const card = { id: 'a1', kind: 'permission', name: 'varic-runtimes install python@3.9.25', question: 'Install?' }
  const t = { ...emptyThread(), asks: [card] }
  const [q] = pendingQuestions(t, null, true)
  assert.ok(q.options.some(o => o.label === 'Don’t install (setup stops)'), JSON.stringify(q.options))
  assert.equal(foldOf(card, 'no').answer, 'Don’t install (setup stops)')
  assert.equal(foldOf({ ...card, name: 'brew install jq' }, 'no').answer, 'Don’t, find another way')
})

test('a refused write is a row that says varic will not write it', () => {
  const t = { ...emptyThread(), steps: [{ id: 'write settings.py', state: 'failed', refused: true, reason: 'tracked' }] }
  const [row] = C.runTraceSteps(t, null)
  assert.equal(row.stateSuffix, '— refused: varic won’t write this')
  assert.equal(row.detail, 'tracked')
})
