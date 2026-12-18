// Setup is ONE conversation (conversational setup, 2026-09-28), and these are its promises as
// behaviour — each one a thing a person would notice broken, none of them visible in a
// screenshot of a single state:
//
//   · the "Try it yourself / I'll tell you how" choice is offered the first time only
//   · a message sent while setup runs lands IN that run — it never replaces it
//   · the controls that start a run are hidden while one is going or stopping
//   · an answer continues the run that asked, and a reload brings back the open question
//   · a credential typed or given never paints: masked in the echo, dots in the fold-back
//
// The React-free leaves and the REAL `setupApi.ts` run here; only axios, fetch and the two
// React-bound imports are stubbed.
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
const outDir = mkdtempSync(join(tmpdir(), 'setup-conversation-'))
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

test('the mode chooser is offered on the first visit, and never again', () => {
  assert.equal(gates({ first_time: true }).chooser, true)
  assert.equal(gates({ first_time: false }).chooser, false, 'a project with any history is never asked')
  assert.equal(gates({}).chooser, false, 'an older server that sends no first_time never shows it')
})

test('the chooser gives way the moment anything starts', () => {
  assert.equal(gates({ first_time: true }, T.emptyThread(), true).chooser, false, 'this tab streaming')
  assert.equal(gates({ first_time: true, running: true }, T.emptyThread(), false, true).chooser, false, 'another run')
  assert.equal(gates({ first_time: true, queued: true }).chooser, false, 'queued for a box')
  const briefing = { ...T.emptyThread(), phase: 'awaiting-brief' }
  assert.equal(gates({ first_time: true }, briefing).chooser, false, '"I\'ll tell you how" was chosen')
})

test('a status question asked before anything ran keeps the first-time choice (R733)', () => {
  const status = { first_time: true, transcript: [{ kind: 'status', asked: 'status?', text: 'Nothing is running.' }] }
  const reloaded = V.threadFromStatus({ supported: true, recipe: null, ...status })
  assert.equal(reloaded.messages.length, 2, 'the exchange still shows')
  assert.equal(gates(status, reloaded).chooser, true, 'after a reload')
  const spoke = { ...T.emptyThread(), messages: [{ kind: 'you', text: 'use port 4000', at: 0 }] }
  assert.equal(gates(status, spoke).chooser, false, 'a real message still ends the choice')
})

test('"Try it yourself" is the recommendation, and the copy promises the right machine', () => {
  assert.match(V.tryItLine(true), /this computer, and ask before installing anything on the machine/)
  assert.match(V.tryItLine(false), /on the worker\. Message me any time\./)
  assert.match(V.TELL_YOU_LINE, /Nothing runs until you send/)
})

test('"I\'ll tell you how" runs nothing: the composer asks for the brief and no start button shows', () => {
  const briefing = { ...T.emptyThread(), phase: 'awaiting-brief' }
  assert.equal(V.composerPlaceholder(briefing, { live: false, questionOpen: false, knows: false }), V.BRIEF_PLACEHOLDER)
  assert.match(V.BRIEF_PLACEHOLDER, /doc or blog URLs, credentials/)
  assert.equal(V.dockShowsStart({ running: false, stopping: false, loading: false, chooser: false, phase: 'awaiting-brief' }), false)
})

// ── Talking to a run that is going ─────────────────────────────────────────────────────

test('a message sent while setup runs is a `say`, never a replace', async () => {
  const bodies = fetchReturning(() => new Response(JSON.stringify({ delivered: true }), { status: 202 }))
  const seen = await new Promise(done => {
    const s = { delivered: 0, queued: 0, errors: [], opened: 0 }
    setupApi.talk(1, { say: 'use pnpm' }, () => {}, () => {}, d => s.errors.push(d), () => { s.queued += 1 },
      { onDelivered: () => { s.delivered += 1; done(s) }, onOpen: () => { s.opened += 1 } })
  })
  assert.deepEqual(bodies, [{ say: 'use pnpm', replies: true }])
  assert.equal(seen.delivered, 1, 'the live run took it')
  assert.equal(seen.queued, 0, 'a delivered message is not a queued press')
  assert.equal(seen.opened, 0, 'and no second stream was opened')
  assert.deepEqual(seen.errors, [])
})

test('with nothing live, the message starts a run and its response IS the stream', async () => {
  fetchReturning(() => new Response('data: {"kind":"event","event":"you_said","text":"use pnpm"}\n\ndata: {"kind":"done","verified":true}\n\n', { status: 200 }))
  const seen = await new Promise(done => {
    const s = { frames: [], opened: 0 }
    setupApi.talk(1, { say: 'use pnpm' }, f => s.frames.push(f), () => done(s), () => done(s), () => {},
      { onOpen: () => { s.opened += 1 } })
  })
  assert.equal(seen.opened, 1)
  assert.deepEqual(seen.frames.map(f => f.event), ['you_said'])
})

test('the run keeps every row when the person talks to it — nothing starts over', () => {
  let t = T.applyFrame({ ...T.emptyThread(), phase: 'running' }, ev('step_finished', { id: 'npm install', state: 'ok' }))
  t = { ...t, messages: [...t.messages, { kind: 'you', text: 'use pnpm', at: 1, pending: true }] }
  t = T.applyFrame(t, ev('you_said', { text: 'use pnpm' }))
  t = T.applyFrame(t, ev('said', { text: 'Switching to pnpm.' }))
  assert.deepEqual(t.steps.map(s => s.id), ['npm install'], 'the step that already ran is still there')
  assert.deepEqual(t.messages.map(m => [m.kind, m.text, Boolean(m.pending)]),
    [['you', 'use pnpm', false], ['said', 'Switching to pnpm.', false]], 'one bubble, confirmed — never two')
})

test('a message to a finished conversation puts it back to work', () => {
  const done = T.applyFrame({ ...T.emptyThread(), phase: 'running' }, ev('done', { frame: { kind: 'done', verified: true, runbook: '# Run' } }))
  assert.equal(done.phase, 'done')
  assert.equal(V.composerPlaceholder(done, { live: true, questionOpen: false, knows: true }), C.DONE_PLACEHOLDER)
  assert.match(C.DONE_PLACEHOLDER, /^Setup is done\./)
  assert.equal(T.applyFrame(done, ev('you_said', { text: 'also seed the db' })).phase, 'running')
})

test('while it runs the composer says it reads before its next step', () => {
  const running = { ...T.emptyThread(), phase: 'running' }
  assert.equal(V.composerPlaceholder(running, { live: true, questionOpen: false, knows: false }),
    'Message setup. It reads this before its next step.')
})

test('a pipe that dies under a live conversation is a reconnect, not a failure', async () => {
  fetchReturning(() => new Response('data: {"kind":"event","event":"said","text":"Installing."}\n\n', { status: 200 }))
  const seen = await new Promise(done => {
    const s = { lost: [], errors: [] }
    setupApi.capture(1, [], () => {}, () => done(s), d => { s.errors.push(d); done(s) }, () => {},
      { onLost: d => { s.lost.push(d); done(s) } })
  })
  assert.equal(seen.lost.length, 1)
  assert.match(seen.lost[0], /carries on/)
  assert.deepEqual(seen.errors, [], 'no failure card over a run that is still going')
})

// ── One Stop; the start controls hide while running ────────────────────────────────────

test('Set up again and Start it up are hidden while a run is going or stopping', () => {
  const base = { running: false, stopping: false, loading: false, chooser: false, phase: 'idle' }
  assert.equal(V.dockShowsStart(base), true)
  assert.equal(V.dockShowsStart({ ...base, running: true }), false, 'a run this tab streams or only sees')
  assert.equal(V.dockShowsStart({ ...base, stopping: true }), false, 'a stop lands between commands')
  assert.equal(V.dockShowsStart({ ...base, chooser: true }), false, 'the chooser is the choice')
})

test('a run another window started counts as running, so the start controls hide for it too', () => {
  assert.equal(gates({ running: true }, T.emptyThread(), false, true).running, true)
  assert.equal(gates({ running: true }, T.emptyThread(), true, false).running, true)
})

test('Stop posts {stop: true}, then lets the stream go', async () => {
  posts.length = 0
  let letGo = 0
  const g = G.useSetupGates(
    { status: { supported: true, recipe: null }, thread: T.emptyThread(), recipe: null, streaming: true, serverRun: false },
    () => setupApi.stop(42),
    () => { letGo += 1 },
  )
  g.stop()
  await new Promise(r => setTimeout(r, 0))
  assert.deepEqual(posts.map(p => [p.url, p.body]), [['/api/devtools/setup/capture/', { stop: true }]])
  assert.equal(letGo, 1)
})

test('the setup tab passes lint (no bare browser globals, no raw DOM)', async () => {
  const root = resolve(here, '../../..')
  const { ESLint } = createRequire(join(root, 'package.json'))('eslint')
  const results = await new ESLint({ cwd: root }).lintFiles([join(TAB, '*.ts*')])
  assert.ok(results.length > 10, 'the tab was actually linted')
  for (const r of results) assert.equal(r.errorCount, 0, `${r.filePath}: ${JSON.stringify(r.messages)}`)
})

// ── Questions answered in place ─────────────────────────────────────────────────────────

const PERMISSION = { id: 'ask-1', kind: 'permission', question: 'Install postgresql@16 on this Mac?', options: ['yes', 'no'], recommended: '', name: 'brew install postgresql@16', why: 'the repo pins postgres 16' }
const QUESTION = { id: 'ask-2', kind: 'question', question: 'Which port?', options: ['3000', '5173'], recommended: '5173', why: 'vite.config says 5173' }
const SECRET = { id: 'ask-3', kind: 'secret', question: 'Paste the database URL', options: [], recommended: '', name: 'DATABASE_URL' }

test('a permission card asks the server\'s question, with Allow recommended and the reason beside it', () => {
  const t = T.applyFrame({ ...T.emptyThread(), phase: 'running' }, ev('needs_you', { ask: PERMISSION }))
  const [local] = V.pendingQuestions(t, null, true)
  assert.equal(local.text, 'Install postgresql@16 on this Mac?')
  const bare = T.applyFrame({ ...T.emptyThread(), phase: 'running' },
    ev('needs_you', { ask: { ...PERMISSION, id: 'ask-9', question: '', name: 'git commit -m wip' } }))
  assert.equal(V.pendingQuestions(bare, null, true)[0].text, 'Let setup run `git commit -m wip` on this computer?')
  assert.equal(V.pendingQuestions(bare, null, false)[0].text, 'Let setup run `git commit -m wip` on the worker?')
  assert.deepEqual(local.options.map(o => [o.label, o.recommended, o.evidence]),
    [['Allow', true, 'the repo pins postgres 16'], ['Don’t, find another way', false, '']])
})

test('a question shows the recommended answer first-class', () => {
  const t = T.applyFrame(T.emptyThread(), ev('needs_you', { ask: QUESTION }))
  const [q] = V.pendingQuestions(t, null, true)
  assert.deepEqual(q.options.map(o => [o.label, o.recommended]), [['3000', false], ['5173', true]])
  assert.equal(V.composerPlaceholder(t, { live: true, questionOpen: true, knows: false }), 'Or type your own answer…')
})

test('an answer continues the run that asked: {id, value} on the same path, no replace', async () => {
  let t = T.applyFrame({ ...T.emptyThread(), phase: 'running' }, ev('needs_you', { ask: PERMISSION }))
  const qs = V.pendingQuestions(t, null, true)
  const plan = V.answerPlan(t, qs, [{ id: 'ask-1', option: 'yes' }])
  assert.deepEqual(plan.answers, [{ id: 'ask-1', value: 'yes' }])
  assert.deepEqual(plan.approve, [], 'no fresh capture carries it')
  const bodies = fetchReturning(() => new Response(JSON.stringify({ delivered: true }), { status: 202 }))
  await new Promise(done => setupApi.talk(1, { answer: plan.answers[0] }, () => {}, () => {}, () => {}, () => {}, { onDelivered: done }))
  assert.deepEqual(bodies, [{ answer: { id: 'ask-1', value: 'yes' } }])
})

test('an answered question folds back once — the tab\'s answer and the server\'s echo are one', () => {
  let t = T.applyFrame({ ...T.emptyThread(), phase: 'running' }, ev('needs_you', { ask: QUESTION }))
  assert.equal(t.phase, 'needs-you')
  t = T.answerThread(t, 'ask-2', '5173')
  t = T.applyFrame(t, ev('answered', { id: 'ask-2', value: '5173' }))
  assert.deepEqual(t.asks, [])
  assert.deepEqual(t.folds.map(f => [f.question, f.answer]), [['Which port?', '5173']])
  assert.equal(t.phase, 'running', 'the same run carries on')
})

test('the badge says a question is waiting, never "Setting up", and a pause is a pause', () => {
  const asking = T.applyFrame({ ...T.emptyThread(), phase: 'running' }, ev('needs_you', { ask: QUESTION }))
  assert.deepEqual(V.statusBadge(asking, true), { label: 'Waiting for your answer', tone: 'warning' })
  assert.deepEqual(V.statusBadge({ ...T.emptyThread(), phase: 'running' }, true), { label: 'Setting up', tone: 'neutral' })
  const paused = T.applyFrame(asking, { kind: 'done', paused: true, detail: 'Paused. Send a message to continue.' })
  assert.deepEqual(V.statusBadge(paused, false), { label: 'Paused', tone: 'neutral' })
  assert.equal(paused.asks.length, 1, 'the question survives the pause')
  assert.equal(V.statusBadge(T.emptyThread(), false), null)
})

test('a run just started is being set up, and a finished one that was closed is not a stopped one', () => {
  const starting = { ...T.emptyThread(), messages: [{ kind: 'you', text: 'Try it yourself', at: 0 }] }
  assert.deepEqual(V.statusBadge(starting, true), { label: 'Setting up', tone: 'neutral' })
  assert.equal(V.turnActive(T.stopThread(starting), true), false, 'stopped is idle too, and is not starting')
  const finished = T.stopThread({ ...T.emptyThread(), verified: true, runbook: '# how' })
  assert.equal(C.stoppedLine(finished), 'You stopped setup. What it worked out is kept, and what it started has been stopped.')
  assert.match(C.stoppedLine(T.stopThread(T.emptyThread())), /^You stopped setup\./)
  assert.equal(C.stoppedLine({ ...finished, stoppedNote: 'the server said' }), 'the server said')
})

// ── Reload ──────────────────────────────────────────────────────────────────────────────

const RELOADED = {
  supported: true, recipe: null, running: true, state: 'waiting_for_you',
  transcript: [
    { kind: 'you', text: 'the db is fake, DATABASE_URL=••••' },
    { kind: 'said', text: 'Reading the repo.' },
    { kind: 'step', id: 'pnpm install', state: 'ok' },
    { kind: 'step', id: 'curl http://169.254.169.254', state: 'refused', why: 'metadata address' },
    { kind: 'ask', ask: QUESTION },
    { kind: 'ask', ask: PERMISSION },
    { kind: 'answered', id: 'ask-1', value: 'yes' },
    { kind: 'state', state: 'waiting_for_you' },
  ],
  pending_asks: [QUESTION],
}

test('a reload mid-run rebuilds the whole thread and the question still open', () => {
  const t = V.threadFromStatus(RELOADED)
  assert.deepEqual(t.messages.map(m => [m.kind, m.text, m.at]),
    [['you', 'the db is fake, DATABASE_URL=••••', 0], ['said', 'Reading the repo.', 0],
      ['answer', 'Install postgresql@16 on this Mac?', 2]], 'the answer sits where it was given')
  assert.deepEqual(t.steps.map(s => [s.id, s.state, Boolean(s.refused)]),
    [['pnpm install', 'ok', false], ['curl http://169.254.169.254', 'failed', true]])
  assert.deepEqual(t.asks.map(a => a.id), ['ask-2'], 'the open question is back')
  assert.deepEqual(t.folds.map(f => f.answer), ['Allow'], 'and the answered one folds back')
  assert.equal(t.phase, 'needs-you')
  assert.equal(V.pendingQuestions(t, null, true)[0].text, 'Which port?')
})

test('a reload of a paused conversation says paused, and how to pick it up', () => {
  const t = V.threadFromStatus({ supported: true, recipe: null, running: false, state: 'paused',
    transcript: [{ kind: 'you', text: 'go' }, { kind: 'state', state: 'paused' }], pending_asks: [] })
  assert.equal(t.phase, 'paused')
  assert.equal(V.pausedLine(true), 'Paused. Send a message to continue.')
  assert.equal(V.pausedLine(false), 'Paused. Send a message to continue.', 'a pause tears the box down, so nothing is "kept"')
})

test('a pause over a setup that worked reads as done, live and after a reload', () => {
  const verdict = { kind: 'verdict', verified: true, partial: false, blocked_by: '', why_not_recorded: '', app_url: '' }
  const reloaded = V.threadFromStatus({ supported: true, recipe: null, running: false, state: 'paused',
    transcript: [{ kind: 'you', text: 'go' }, verdict, { kind: 'state', state: 'paused' }], pending_asks: [] })
  assert.equal(reloaded.phase, 'paused')
  assert.equal(C.restingOnSuccess(reloaded), true)
  assert.deepEqual(V.statusBadge(reloaded, false), { label: 'Done', tone: 'neutral' })
  const said = { live: false, questionOpen: false, knows: true }
  assert.equal(V.composerPlaceholder(reloaded, said), C.DONE_PLACEHOLDER)

  // Live: the pause frame carries no verdict, and must not take the proven one back.
  const done = T.applyFrame({ ...T.emptyThread(), phase: 'running' }, { kind: 'done', verified: true })
  const live = T.applyFrame(done, { kind: 'done', paused: true, detail: 'Paused. Send a message to continue.' })
  assert.equal(live.verified, true)
  assert.deepEqual(V.statusBadge(live, false), { label: 'Done', tone: 'neutral' })

  // A pause over work that had NOT finished still says so.
  const unfinished = V.threadFromStatus({ supported: true, recipe: null, running: false, state: 'paused',
    transcript: [{ kind: 'you', text: 'go' }, { kind: 'state', state: 'paused' }], pending_asks: [] })
  assert.equal(C.restingOnSuccess(unfinished), false)
  assert.deepEqual(V.statusBadge(unfinished, false), { label: 'Paused', tone: 'neutral' })
  assert.equal(V.composerPlaceholder(unfinished, said), V.PAUSED_PLACEHOLDER)
})

test('a poll never takes back what this tab just said or answered', () => {
  let mine = V.threadFromStatus(RELOADED)
  mine = { ...mine, messages: [...mine.messages, { kind: 'you', text: 'use 3000', at: 2, pending: true }] }
  mine = T.answerThread(mine, 'ask-2', '3000')
  const again = V.threadFromStatus(RELOADED, mine)
  assert.equal(again.messages.filter(m => m.kind === 'you').at(-1).text, 'use 3000', 'not recorded yet, still on screen')
  assert.deepEqual(again.asks, [], 'answered here, not asked again')
  const landed = V.threadFromStatus({ ...RELOADED, transcript: [...RELOADED.transcript, { kind: 'you', text: 'use 3000' }] }, mine)
  assert.equal(landed.messages.filter(m => m.text === 'use 3000').length, 1, 'once it lands, once on screen')
})

test('a library has no server: verified says its checks pass, never that it is running', () => {
  const lib = { verified: true, partial: false, blockedBy: '', appUrl: '', endCheck: [{ kind: 'cmd_exit_zero', cmd: 'pytest' }] }
  assert.equal(V.verdictLine(lib, true), 'Verified. Its checks pass')
  assert.equal(V.verdictLine(lib, true, false), 'Verified. Its checks pass', 'nothing was running, so nothing stopped')
  assert.equal(V.verdictLine({ ...lib, endCheck: [{ kind: 'http_ok', url: 'http://localhost:3000' }] }, true), 'Verified. It’s running')
  assert.equal(V.verdictLine({ ...lib, appUrl: 'http://localhost:3000' }, true), 'Verified. It’s running')
  assert.equal(V.verdictLine({ ...lib, endCheck: [] }, true), 'Verified. It’s running', 'no end check reported: unchanged')
  assert.equal(V.verdictLine(lib, false), 'Verified on the worker')
})

test('the verdict line says what Varic proved, in the plane\'s words', () => {
  assert.equal(V.verdictLine({ verified: true, partial: false, blockedBy: '' }, true), 'Verified. It’s running')
  assert.equal(V.verdictLine({ verified: true, partial: false, blockedBy: '' }, false), 'Verified on the worker')
  assert.equal(V.verdictLine({ verified: false, partial: true, blockedBy: '' }, true), 'Partly verified: some values were made up')
  assert.equal(V.verdictLine({ verified: false, partial: false, blockedBy: 'Node 22 is needed' }, true), 'Blocked: Node 22 is needed')
})

test('the top bar says waiting and paused in words, from the served status alone', () => {
  const waiting = R.runRepoState({ supported: true, recipe: null, running: true, state: 'waiting_for_you' }, T.emptyThread())
  assert.equal(waiting.kind, 'needs-you')
  assert.match(waiting.name, /waiting for your answer/)
  const paused = R.runRepoState({ supported: true, recipe: null, running: false, state: 'paused' }, T.emptyThread())
  assert.equal(paused.kind, 'paused')
  assert.equal(paused.tone, 'none', 'a pause is not a failure')
})

// ── Credentials never paint ─────────────────────────────────────────────────────────────

test('a KEY=value typed in the composer is masked in this tab\'s own echo', () => {
  assert.equal(V.maskSecrets('the db is DATABASE_URL=postgres://u:hunter2@h/db ok'), 'the db is DATABASE_URL=•••• ok')
  assert.equal(V.maskSecrets('api_key = "sk-123" and password=hunter2'), 'api_key = •••• and password=••••')
  assert.equal(V.maskSecrets('read https://example.com/docs first'), 'read https://example.com/docs first')
  assert.equal(V.maskSecrets('the database password is correct-horse-9'), 'the database password is ••••')
})

test('a setting that is not a secret is shown as typed (Run 3: PORT=3123 painted as dots)', () => {
  const said = 'use PORT=3123, HOST=0.0.0.0, NODE_ENV=development and API_URL=http://localhost:4000/api'
  assert.equal(V.maskSecrets(said), said)
  assert.equal(V.maskSecrets('REDIS_URL=redis://app:s3cr3t@localhost:6379'), 'REDIS_URL=redis://app:••••@localhost:6379')
  assert.equal(V.maskSecrets('STRIPE_SECRET_KEY=sk_live_1 and GITHUB_TOKEN=ghp_x'), 'STRIPE_SECRET_KEY=•••• and GITHUB_TOKEN=••••')
})

test('the server\'s echo never un-masks what this tab already masked', () => {
  let t = { ...T.emptyThread(), phase: 'running',
    messages: [{ kind: 'you', text: V.maskSecrets('password is hunter22'), at: 0, pending: true }] }
  t = T.applyFrame(t, ev('you_said', { text: 'password is hunter22' }))
  assert.deepEqual(t.messages.map(m => [m.text, Boolean(m.pending)]), [['password is ••••', false]])
})

test('a saved secret is a chip by NAME, and a secret answer folds back as dots', () => {
  let t = T.applyFrame({ ...T.emptyThread(), phase: 'running' }, ev('secret_saved', { name: 'DATABASE_URL' }))
  assert.deepEqual(t.messages.map(m => [m.kind, m.text]), [['secret', 'DATABASE_URL']])
  t = T.applyFrame(t, ev('needs_you', { ask: SECRET }))
  const qs = V.pendingQuestions(t, null, false)
  assert.equal(qs[0].kind, 'secret')
  const plan = V.answerPlan(t, qs, [{ id: 'ask-3', secret: 'postgres://u:hunter2@h/db' }])
  assert.deepEqual(plan.secrets, { DATABASE_URL: 'postgres://u:hunter2@h/db' }, 'the value goes to the project env')
  assert.deepEqual(plan.answers, [{ id: 'ask-3', value: 'saved' }], 'and never rides the answer')
  t = T.answerThread(t, 'ask-3', 'saved')
  assert.equal(t.folds[0].answer, '••••••••')
  assert.equal(V.secretSavedLine(true), 'saved as a project secret on this computer')
  assert.equal(V.secretSavedLine(false), 'saved as a project secret, shared with the team')
})

test('a reloaded thread keeps a saved secret as its name only', () => {
  const t = V.threadFromStatus({ supported: true, recipe: null, state: 'working', running: true,
    transcript: [{ kind: 'you', text: 'DATABASE_URL=••••' }, { kind: 'secret', name: 'DATABASE_URL' }] })
  assert.deepEqual(t.messages.map(m => [m.kind, m.text]), [['you', 'DATABASE_URL=••••'], ['secret', 'DATABASE_URL']])
})

// ── Talk and trace, in order ────────────────────────────────────────────────────────────

test('a message sits after the commands that ran before it was said', () => {
  const segs = V.threadSegments([
    { kind: 'you', text: 'go', at: 0 },
    { kind: 'said', text: 'installing', at: 0 },
    { kind: 'you', text: 'use pnpm', at: 2 },
  ], 3)
  assert.deepEqual(segs.map(s => s.kind === 'talk' ? s.messages.map(m => m.text) : [s.from, s.to]),
    [['go', 'installing'], [0, 2], ['use pnpm'], [2, 3]])
})

test('a page the agent read is a "Read <url>" step, whether it worked, failed or was refused', () => {
  let t = { ...T.emptyThread(), phase: 'running' }
  t = T.applyFrame(t, ev('step_finished', { id: 'read https://docs.example.com/run', state: 'ok' }))
  t = T.applyFrame(t, ev('step_finished', { id: 'read https://gone.example.com/', state: 'failed' }))
  t = T.applyFrame(t, ev('step_refused', { id: 'read http://169.254.169.254/', argv: ['read_url', 'http://169.254.169.254/'],
    why: 'varic refused this: 169.254.169.254 is the cloud metadata service' }))
  const rows = C.runTraceSteps({ ...t, phase: 'waiting' }, null)
  assert.deepEqual(rows.map(r => [r.label, r.state, r.stateSuffix ?? '']), [
    ['Read https://docs.example.com/run', 'done', ''],
    ['Read https://gone.example.com/', 'failed', ''],
    ['Read http://169.254.169.254/', 'stopped', '— refused'],
  ])
  assert.match(rows[2].detail, /metadata service/)
})

test('a reload draws the same Read steps from the transcript', () => {
  const t = V.threadFromStatus({ supported: true, recipe: null, running: false, transcript: [
    { kind: 'step', id: 'read https://docs.example.com/run', state: 'ok' },
    { kind: 'step', id: 'read http://10.0.0.5/', state: 'refused', why: 'a private or internal address' },
  ] })
  const rows = C.runTraceSteps(t, null)
  assert.deepEqual(rows.map(r => [r.label, r.state]), [
    ['Read https://docs.example.com/run', 'done'], ['Read http://10.0.0.5/', 'stopped'],
  ])
})

// ── What failed, and when it may say so ────────────────────────────────────────────────

const FAILED_THEN_ASKED = {
  supported: true, recipe: null, running: true, state: 'waiting_for_you',
  transcript: [
    { kind: 'you', text: 'set it up' },
    { kind: 'step', id: 'docker compose version', state: 'failed', why: 'exit 127' },
    { kind: 'ask', ask: { id: 'ask-1', kind: 'choice', question: 'Fake the database?' } },
    { kind: 'state', state: 'waiting_for_you' },
  ],
  pending_asks: [{ id: 'ask-1', kind: 'choice', question: 'Fake the database?' }],
}

test('a failed step never shows under a question the run is waiting on, live or reloaded', () => {
  const live = { ...T.emptyThread(), phase: 'running',
    messages: [{ kind: 'you', text: 'set it up', at: 0 }],
    steps: [{ id: 'docker compose version', state: 'failed', reason: 'exit 127' }] }
  assert.equal(V.attemptFailedStep(live, false), null, 'while it works, the failure is a trace row, not a card')
  assert.equal(V.attemptFailedStep(live, true), null, 'a question is open: waiting, not failed')
  const reloaded = V.threadFromStatus(FAILED_THEN_ASKED)
  const open = V.pendingQuestions(reloaded, null, false).length > 0
  assert.equal(open, true)
  assert.equal(V.attemptFailedStep(reloaded, open), null, 'a reload rebuilds the same page')
})

test('an answer starts a new attempt: the step that failed before it is history', () => {
  const t = V.threadFromStatus({ ...FAILED_THEN_ASKED, state: 'working', pending_asks: [],
    transcript: [...FAILED_THEN_ASKED.transcript, { kind: 'answered', id: 'ask-1', value: 'yes' }] })
  assert.equal(V.attemptFailedStep(t, false), null)
})
