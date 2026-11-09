// Stop, the page's one brake, and what it says it did.
//
// A stop is cooperative: it lands at the next command boundary, so the page may not claim the
// run is over the moment the request comes back — and a stop is a decision, never painted as a
// failure. Sentences no screenshot can check, which is why they are here.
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
const outDir = mkdtempSync(join(tmpdir(), 'setup-stop-test-'))
const SRC = join(here, '../src/pages/DevToolsPage/HowToRunTab')

function compile(name) {
  const js = transformSync(readFileSync(join(SRC, `${name}.ts`), 'utf8'), { loader: 'ts', format: 'esm' }).code
  writeFileSync(join(outDir, `${name}.mjs`), js.replace(/(['"])\.\/(setupThread|setupAsks|setupCopy|unwatchedCopy|setupConversation)\1/g, "'./$2.mjs'"))
}
for (const m of ['setupThread', 'setupAsks', 'setupCopy', 'unwatchedCopy', 'setupConversation']) compile(m)
const T = await import(join(outDir, 'setupThread.mjs'))
const C = await import(join(outDir, 'setupCopy.mjs'))
const U = await import(join(outDir, 'unwatchedCopy.mjs'))
const V = await import(join(outDir, 'setupConversation.mjs'))

test('Stop is one word and one accessible name', () => {
  assert.equal(U.STOP_LABEL, 'Stop')
  assert.equal(U.STOP_NAME, 'Stop setup')
})

test('beside "Done" the brake ends the session, it does not "Stop" work that is over', () => {
  // Run 3: "Stop" sat beside "Done. Ask for changes below", as if something were running.
  assert.deepEqual(U.stopControl(true), { label: U.STOP_LABEL, name: U.STOP_NAME })
  const idle = U.stopControl(false)
  assert.equal(idle.label, 'End session')
  assert.match(idle.name, /stops what it started/)
})

test('Stop says it is STOPPING, and never that it has stopped', () => {
  // A cooperative stop lands at a command boundary. Saying "stopped" when the request
  // returns is the disconnect's old lie moved to a new place: the run is still spending
  // behind a page that says it is over.
  assert.match(U.STOPPING_NOTE, /is stopping/)
  assert.doesNotMatch(U.STOPPING_NOTE, /\bhas stopped\b|\bis stopped\b|\bstopped it\b/)
  // It says WHY it is not instant, and who will say when it is.
  assert.match(U.STOPPING_NOTE, /between commands/)
  assert.match(U.STOPPING_NOTE, /this page says so when it has actually stopped/)
  // And it never sends anyone hunting for a transcript that does not exist.
  assert.doesNotMatch(U.STOPPING_NOTE, /\blog\b|transcript|view/i)
})

test('stopping a REPLAY says what it is leaving running; stopping a capture does not', () => {
  // The only place this fact can reach the person who stopped it from HERE. The server's own
  // sentence rides the replay's terminal frame, which goes to the window that was streaming
  // it — and that is precisely not this one.
  assert.equal(U.stoppingNote('capture'), U.STOPPING_NOTE)
  assert.equal(U.stoppingNote(undefined), U.STOPPING_NOTE)
  assert.doesNotMatch(U.stoppingNote('capture'), /keeps running/)

  const replay = U.stoppingNote('replay')
  assert.ok(replay.startsWith(U.STOPPING_NOTE), 'the stopping half must still be said first')
  assert.match(replay, /keeps running on your machine/)
  assert.match(replay, /dev servers, containers/)
  // Still not a promise it has stopped, and still no log to go and find.
  assert.doesNotMatch(replay, /\bhas stopped\b|\bis stopped\b/)
  assert.doesNotMatch(replay, /\blog\b|transcript/i)
})

test('a stop that arrives as a terminal frame is a decision, not a failure', () => {
  // `/setup/run/` streams its stop down the pipe, so this frame reaches the reducer — and
  // the ordinary `done` road paints an unverified run `failed`. Red for a person's own
  // decision is the thing this surface refuses to do everywhere else.
  const before = { ...T.emptyThread(), phase: 'running', currentStepId: 'npm run dev' }
  const stopped = T.applyFrame(before, {
    kind: 'done', stopped: true, verified: false,
    detail: 'Varic stopped starting this project up because you pressed Stop. Anything it ' +
      'had already started — dev servers, containers, databases — is still running on your machine.',
    report: { steps: [{ id: 'npm ci', state: 'ok' }], end_passed: false, end_details: [] },
  })
  assert.equal(stopped.phase, 'idle')
  assert.equal(stopped.stopped, true)
  assert.equal(stopped.currentStepId, '')
  // The transcript survives it: what happened on the machine happened.
  assert.equal(stopped.steps.length, 1)
  assert.equal(T.threadVisible(stopped), true)
})

test('a stopped REPLAY says what is still running; a stopped capture keeps its own words', () => {
  // The server's sentence wins, verbatim — it is the only half that knows a dev server was
  // left up, and a person who is not told goes hunting for what is holding port 3000.
  const note = 'Varic stopped starting this project up because you pressed Stop. Anything it ' +
    'had already started — dev servers, containers, databases — is still running on your machine.'
  const replay = T.applyFrame(T.emptyThread(), { kind: 'done', stopped: true, detail: note })
  assert.equal(C.stoppedLine(replay), note)
  assert.match(C.stoppedLine(replay), /still running on your machine/)

  // This tab stopping its own capture stream has no terminal frame at all, so it keeps the
  // default — and that one must never claim anything is still running.
  const capture = T.stopThread(T.emptyThread())
  assert.equal(capture.stoppedNote, '')
  assert.match(C.stoppedLine(capture), /You stopped setup/)
  assert.doesNotMatch(C.stoppedLine(capture), /dev servers/)
})

test('the scan says which phase it is in, and nothing else', () => {
  const t = T.emptyThread()
  assert.equal(C.scanPhaseLine({ ...t, phase: 'scanning' }), 'Reading the repo…')
  assert.equal(C.scanPhaseLine({ ...t, phase: 'planning' }), 'Working out the steps…')
  assert.equal(C.scanTraceSteps({ ...t, scanned: ['package.json'] }).length, 1)
})

test('two refusals are two rows, not one row under an empty id', () => {
  let t = T.emptyThread()
  t = T.applyFrame(t, { kind: 'event', event: 'step_refused', id: 'sudo ls', argv: ['sudo', 'ls'], why: 'x' })
  t = T.applyFrame(t, { kind: 'event', event: 'step_refused', id: 'sudo id', argv: ['sudo', 'id'], why: 'x' })
  assert.deepEqual(t.steps.map(s => s.id), ['sudo ls', 'sudo id'])
})

test('a stopped run’s terminal frame keeps its question on the thread', () => {
  const ask = { kind: 'permission', name: 'node seed.js', why: 'a script this run wrote' }
  const t = T.applyFrame(T.emptyThread(), { kind: 'done', stopped: true, detail: 'stopped', asks: [ask] })
  assert.equal(t.stopped, true)
  assert.equal(V.pendingQuestions(t, null, false)[0].approves, 'node seed.js')
})

test('a stop on a box says the sandbox is gone, and what it keeps', () => {
  const t = T.stopThread(T.emptyThread())
  assert.match(C.stoppedLine(t, true), /sandbox/)
  assert.doesNotMatch(C.stoppedLine(t, true), /your machine/)
  // Saved secrets and a recorded runbook outlive the sandbox; "nothing is left" was false.
  assert.doesNotMatch(C.stoppedLine(t, true), /nothing it did is left/)
  assert.match(C.stoppedLine(t, true), /secrets you gave it .*are kept/)
  assert.match(C.stoppedLine(t, false), /your machine/)
})

test('stopping on a box says the command in flight is cut short, not finished first', () => {
  // The box kills the command it is on (real box: gone in ~7s); only a laptop finishes it.
  const box = U.stoppingNote('capture', true)
  assert.match(box, /is stopping/)
  assert.match(box, /cuts short the command it is on/)
  assert.doesNotMatch(box, /between commands|finishes the one/)
  assert.match(box, /this page says so when it has actually stopped/)
  assert.equal(U.stoppingNote('capture', false), U.STOPPING_NOTE)
})

test('a `stopped` event mid-conversation leaves the thread on screen, marked stopped', () => {
  let t = T.applyFrame({ ...T.emptyThread(), phase: 'running' }, { kind: 'event', event: 'said', text: 'Installing.' })
  t = T.applyFrame(t, { kind: 'event', event: 'stopped' })
  assert.equal(t.stopped, true)
  assert.equal(t.phase, 'idle')
  assert.equal(T.threadVisible(t), true)
  assert.equal(t.messages.length, 1)
})

// ── "Stop, do X instead" ───────────────────────────────────────────────────────────────────
// What the person sends while the Stop lands is never handed to the run that is stopping, and
// never lost: the server keeps it as the next run's opening, and the page says so.

test('a message sent while it stops is shown waiting for the next run', () => {
  let t = { ...T.emptyThread(), phase: 'idle', stopped: true }
  t = { ...t, messages: [{ kind: 'you', text: 'use sqlite instead', at: 0, pending: true }] }
  t = V.markQueued(t)
  assert.deepEqual(t.messages.map(m => [m.text, Boolean(m.queued), Boolean(m.pending)]), [['use sqlite instead', true, false]])
  assert.match(V.QUEUED_NOTE, /next run/)
})

test('a reload still shows what is waiting, from the status', () => {
  const t = V.threadFromStatus({ transcript: [{ kind: 'you', text: 'set it up' }, { kind: 'state', state: 'stopped' }], pending_asks: [], state: 'stopped', queued_messages: ['use sqlite instead'] })
  const last = t.messages[t.messages.length - 1]
  assert.deepEqual([last.kind, last.text, last.queued], ['you', 'use sqlite instead', true])
})

test('the next run leading with it replaces the waiting line, once', () => {
  let t = V.threadFromStatus({ transcript: [], pending_asks: [], state: 'stopped', queued_messages: ['use sqlite', 'and port 4001'] })
  t = T.applyFrame(V.resumedThread(t), { kind: 'event', event: 'you_said', text: 'use sqlite\n\nand port 4001' })
  assert.deepEqual(t.messages.map(m => [m.text, Boolean(m.queued)]), [['use sqlite\n\nand port 4001', false]])
})

test('the page starts the next run only once the stop has landed', () => {
  const status = { running: false, queued_messages: ['use sqlite instead'] }
  assert.equal(V.resumeKey(status, { streaming: false, stopping: false }), JSON.stringify(['use sqlite instead']))
  assert.equal(V.resumeKey({ ...status, running: true }, { streaming: false, stopping: false }), '')
  assert.equal(V.resumeKey(status, { streaming: true, stopping: false }), '')
  assert.equal(V.resumeKey(status, { streaming: false, stopping: true }), '')
  assert.equal(V.resumeKey({ running: false, queued_messages: [] }, { streaming: false, stopping: false }), '')
})

test('the composer stays open while it stops, and says where the message goes', () => {
  const ph = V.composerPlaceholder(T.emptyThread(), { live: true, questionOpen: false, knows: true, stopping: true })
  assert.match(ph, /next run/)
})

test('a box that went away says so after a reload, not "You stopped setup"', () => {
  // Real box, 2026-10-03: reinstalled mid-run, Stop said "You stopped setup" ten minutes later.
  const why = 'The box running setup went away (reinstalled or offline). Nothing was saved — Set up again.'
  const t = V.threadFromStatus({
    running: false,
    state: 'stopped',
    transcript: [{ kind: 'you', text: 'go' }, { kind: 'state', state: 'stopped', why }],
  })
  assert.equal(t.stopped, true)
  assert.equal(C.stoppedLine(t, true), why)
})

test('"stopping" survives a reload: the server says so while the run lets go', () => {
  assert.equal(V.stoppingNow(false, { running: true, stopping: true }), true)
  assert.equal(V.stoppingNow(false, { running: false, stopping: true }), false)
  assert.equal(V.stoppingNow(false, { running: true }), false)
  assert.equal(V.stoppingNow(true, null), true)
})
