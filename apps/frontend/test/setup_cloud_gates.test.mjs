// What this page offers on a plane that REFUSES HALF OF IT BY NAME.
//
// A cloud setup runs in a sandbox that is destroyed when the run ends, and its stream carries
// keepalives and one terminal frame — nothing else. Three consequences, and every assertion
// here is one of them:
//
//   1. Stop and `run` are refused by name (`can_stop: false`), so the controls resting on
//      them are ABSENT, never disabled. There is no condition a person on that plane could
//      satisfy, and a disabled control invites the hunt for the one that would revive it.
//   2. There are no frames, so the transcript shows only once there is an outcome.
//   3. `healthy` is null by construction, so the green `ready` state is unreachable and red
//      would mean "should be running and is not" — false of every project on that plane.
//
// None of the three is visible in a screenshot: each is a sentence, an absence, or a boolean
// that only goes wrong twenty minutes in. Which is why they are here.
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
const outDir = mkdtempSync(join(tmpdir(), 'setup-cloud-gates-'))
const SRC = join(here, '../src/pages/DevToolsPage/HowToRunTab')

// `useSetupGates.ts` is the one file here that is not a React-free leaf — the hook has to
// live beside the derivation it memoises, or the coupling comment ends up in a file nobody
// reads when they change it. Two four-line stubs buy the real module, and the derivation
// under test is a plain function that touches neither.
writeFileSync(join(outDir, 'react_stub.mjs'),
  'export const useCallback = f => f\nexport const useMemo = f => f()\n')
writeFileSync(join(outDir, 'ui_stub.mjs'), 'export const toaster = { create() {} }\n')

function compile(name) {
  const js = transformSync(readFileSync(join(SRC, `${name}.ts`), 'utf8'), { loader: 'ts', format: 'esm' }).code
  writeFileSync(join(outDir, `${name}.mjs`), js
    .replace(/(['"])\.\/(setupThread|setupAsks|setupCopy|unwatchedCopy|runRepoState|useSetupGates)\1/g, "'./$2.mjs'")
    .replace(/(['"])react\1/g, "'./react_stub.mjs'")
    .replace(/(['"])@varic\/ui\1/g, "'./ui_stub.mjs'"))
}
for (const m of ['setupThread', 'setupAsks', 'setupCopy', 'unwatchedCopy', 'runRepoState', 'useSetupGates']) compile(m)
const G = await import(join(outDir, 'useSetupGates.mjs'))
const R = await import(join(outDir, 'runRepoState.mjs'))
const T = await import(join(outDir, 'setupThread.mjs'))
const U = await import(join(outDir, 'unwatchedCopy.mjs'))

const CLOUD = { supported: true, recipe: null, can_stop: false }
const LOCAL = { supported: true, recipe: null, can_stop: true }

function gates(over = {}) {
  return G.setupGates({
    status: null, thread: T.emptyThread(), recipe: null, streaming: false, serverRun: false,
    ...over,
  })
}

// ── can_stop, and what absence means ────────────────────────────────────────────────

test('an absent can_stop is TRUE — an older plane is a local one, where every control is real', () => {
  // The field is additive on a superset mirror. Reading absence as false would silently strip
  // the brake off every desktop pointed at an orchestrator that predates this change.
  const g = gates({ status: { supported: true, recipe: null } })
  assert.equal(g.canStop, true)
  assert.equal(g.noTranscript, false)
})

test('one server boolean gates both the brakes AND the transcript', () => {
  // The coupling is deliberate: a cancel the agent honours at command boundaries is exactly
  // the loop that could emit steps, so the two arrive together or not at all.
  assert.equal(gates({ status: CLOUD }).canStop, false)
  assert.equal(gates({ status: CLOUD }).noTranscript, true)
  assert.equal(gates({ status: LOCAL }).noTranscript, false)
})

// ── the transcript, only once there is something in it ──────────────────────────────

test('the transcript comes back for a terminal outcome and only then', () => {
  const runbook = { ...T.emptyThread(), runbook: '# how to run' }
  const failed = { ...T.emptyThread(), phase: 'failed', error: 'Nothing was saved.' }
  const blocked = { ...T.emptyThread(), phase: 'failed', blockedBy: 'needed pypi.org' }
  assert.equal(gates({ status: CLOUD, thread: runbook }).showThread, true)
  assert.equal(gates({ status: CLOUD, thread: failed }).showThread, true)
  assert.equal(gates({ status: CLOUD, thread: blocked }).showThread, true)
  // And on local it is never suppressed — the transcript IS the surface there.
  assert.equal(gates({ status: LOCAL, streaming: true }).showThread, true)
})

// ── B: the top bar's dot and, more to the point, its sentence ───────────────────────

test('a cloud project that varic knows how to run is not RED', () => {
  // Red means "should be running and is not". Nothing on this plane is ever meant to stay
  // up — the sandbox is destroyed at the end of every run — so red is false by construction
  // and green is unreachable. No colour claim; the sentence carries all of it.
  const v = R.runRepoState({ ...CLOUD, runbook: '# how', healthy: null }, T.emptyThread())
  assert.equal(v.kind, 'known')
  assert.equal(v.tone, 'none')
  assert.equal(v.name, 'Setup repo — varic has worked out how to run this')
  assert.doesNotMatch(v.name, /not running now/)
})


test('a project on this computer served by the backend rests with no colour claim either', () => {
  // `healthy: null` with no sandbox: nothing stays up once the session is closed.
  const v = R.runRepoState({ ...LOCAL, runbook: '# how', healthy: null, sandboxed: false }, T.emptyThread())
  assert.equal(v.kind, 'known')
  assert.equal(v.tone, 'none')
})

test('local keeps its red known — there, not running IS a thing to say', () => {
  const v = R.runRepoState({ ...LOCAL, runbook: '# how', healthy: false }, T.emptyThread())
  assert.equal(v.kind, 'known')
  assert.equal(v.tone, 'danger')
  assert.match(v.name, /not running now/)
})

test('a failed last attempt is not hidden behind an older runbook', () => {
  // The live gap this closes on BOTH planes: the control is handed `emptyThread()` and cloud
  // returns `recipe: null`, so `verified === 'failed'` and `phase === 'failed'` are both
  // unreachable there. A failed run behind an old runbook read as "varic has worked this out".
  const v = R.runRepoState(
    { ...CLOUD, runbook: '# how', last_attempt: { state: 'failed', reason: 'x', at: '', origin: 'manual' } },
    T.emptyThread(),
  )
  assert.equal(v.kind, 'failed')
  assert.equal(v.tone, 'danger')
  assert.equal(v.name, 'Setup repo — the last setup didn’t finish')
})

test('a queued press is not a spinner: nothing runs until the box claims it', () => {
  // The press claims the run slot at once, so `running` is already true while the unit waits.
  const v = R.runRepoState({ ...CLOUD, running: true, queued: true }, T.emptyThread())
  assert.equal(v.glyph, 'dot')
  assert.notEqual(v.kind, 'running')
})

test('a run in flight outranks whatever the last one concluded', () => {
  const v = R.runRepoState(
    { ...CLOUD, running: true, last_attempt: { state: 'failed', reason: 'x', at: '', origin: 'manual' } },
    T.emptyThread(),
  )
  assert.equal(v.kind, 'running')
  assert.equal(v.name, 'Setup repo — varic is working this out in a sandbox')
})

test('every visible state still says something a screen reader can hear', () => {
  for (const status of [
    { ...CLOUD, running: true },
    { ...CLOUD, runbook: '# how' },
    { ...CLOUD, last_attempt: { state: 'failed', reason: 'x', at: '', origin: 'manual' } },
    CLOUD,
  ]) {
    const v = R.runRepoState(status, T.emptyThread())
    assert.notEqual(v.kind, 'hidden')
    assert.ok(v.name.length > 0)
  }
  // And the control still renders NOTHING where varic cannot be asked at all.
  assert.equal(R.runRepoState({ supported: false, recipe: null }, T.emptyThread()).kind, 'hidden')
})

// ── A5/A6: the two terminals, and only one of them may offer a retry ────────────────

test('a blocked terminal frame takes the road with no Try again on it', () => {
  // The allowlist is the same on the next run, so a retry re-spends twenty minutes to reach
  // the identical wall. `blockedBy` is the resting state that offers no retry; `error` is the
  // card that does.
  const t = T.applyFrame(T.emptyThread(), {
    kind: 'error', blocked: true, detail: 'Setting this up needed to download something…',
  })
  assert.equal(t.blockedBy, 'Setting this up needed to download something…')
  assert.equal(t.error, '')
  assert.equal(t.phase, 'failed')
})

test('a blocked frame with no sentence is just a failure — nothing is invented for the band', () => {
  const t = T.applyFrame(T.emptyThread(), { kind: 'error', blocked: true })
  assert.equal(t.blockedBy, '')
  assert.ok(t.error.length > 0)
})

test('an ordinary error is untouched by the blocked road', () => {
  const t = T.applyFrame(T.emptyThread(), { kind: 'error', detail: 'This run passed twenty minutes…' })
  assert.equal(t.error, 'This run passed twenty minutes…')
  assert.equal(t.blockedBy, '')
})

// ── A4: the run wrote its own row ───────────────────────────────────────────────────

test('a run that stored itself is not offered a Save button', () => {
  // Between the terminal frame landing and the status re-read, `recorded` is still false —
  // and "Save it for the team" appeared for a beat over something already saved. Pressing it
  // wrote the same row twice.
  const t = T.applyFrame(T.emptyThread(), {
    kind: 'done', verified: true, stored: true, runbook: '# how to run',
  })
  assert.equal(t.stored, true)
  const offer = T.recordOffer(t, t.stored, true)
  assert.equal(offer.offered, false)
  assert.equal(offer.sentence, 'Saved with the project — every run and every teammate starts from this')
})

test('a run that did NOT store itself still gets the offer', () => {
  const t = T.applyFrame(T.emptyThread(), { kind: 'done', verified: true, runbook: '# how to run' })
  assert.equal(t.stored, false)
  assert.equal(T.recordOffer(t, false, false).offered, true)
})

// ── M5: a blocked last attempt is a limit of the sandbox, not a failure of the project ──

test('a blocked last attempt takes no red — the wall is the sandbox’s, not the project’s', () => {
  const blocked = { state: 'failed', blocked: true, reason: 'x', at: '', origin: 'manual' }
  const v = R.runRepoState({ ...CLOUD, last_attempt: blocked }, T.emptyThread())
  assert.equal(v.kind, 'blocked')
  assert.equal(v.tone, 'none')
  assert.equal(v.name, 'Setup repo — the sandbox couldn’t reach something this project needs')
  // Still outranks an older runbook, same as a plain failure does.
  assert.equal(R.runRepoState({ ...CLOUD, runbook: '# how', last_attempt: blocked }, T.emptyThread()).kind, 'blocked')
  // And the off-card's own note under it is muted, not danger.
  assert.equal(U.lastAttemptTone(blocked), 'muted')
  assert.equal(U.lastAttemptTone({ ...blocked, blocked: false }), 'danger')
})

// ── R425: a press with no box connected is QUEUED — one card, no spinner, no Stop ──────

test('a queued press is one quiet card: no running spinner, no Stop, no transcript', () => {
  const g = gates({ status: { ...CLOUD, queued: true, queued_reason: 'No worker is connected…' } })
  assert.equal(g.queued, true)
  assert.equal(g.running, false, 'nothing is running yet, so not the spinner branch')
  assert.equal(g.chooser, false, 'and the first-time choice is not offered over it')
  assert.equal(g.canStop, false)
  assert.equal(g.showThread, false)
})

test('the queued card says the run waits for the box, in the mock’s words', () => {
  assert.equal(U.SETUP_QUEUED, 'Setup queued. It starts when your worker connects.')
})

test('a queued run that says why is shown even while this tab is still listening', () => {
  const why = 'OpenAI is not connected for this project yet. Add its key in Settings → AI providers and setup starts on its own.'
  const g = gates({ status: { ...CLOUD, queued: true, queued_reason: why }, streaming: true })
  assert.equal(g.queued, true, 'the reason is what the person needs, not "Reading the repo…"')
  // With no reason it is simply waiting to be picked up: the working view stands.
  assert.equal(gates({ status: { ...CLOUD, queued: true }, streaming: true }).queued, false)
})

test('a box claiming the work flips queued to running', () => {
  const g = gates({ status: { ...CLOUD, running: true }, serverRun: true })
  assert.equal(g.queued, false)
  assert.equal(g.running, true)
})

test('a cloud setup that finished verified and rested is known, not "paused" (R865)', () => {
  // Live 2026-12-18: the verified run rested at once, and the bar said "paused; send a message".
  const done = { state: 'done', reason: '', at: '2026-12-18T00:00:00Z', origin: '', blocked: false }
  const v = R.runRepoState({ ...CLOUD, state: 'paused', runbook: '# how', healthy: null, last_attempt: done }, T.emptyThread())
  assert.equal(v.kind, 'known')
  assert.equal(R.runRepoState({ ...CLOUD, state: 'paused', last_attempt: done }, T.emptyThread()).kind, 'paused')
})
