// The decisions the "How to run" surface makes that no screenshot can check.
//
//   2. WHICH STATE A STEP ROW IS IN. `refused` is varic declining and `needs_you` is a
//      question. Neither is a failure, and painting either one red turns "I need you" into
//      "you broke it".
//   3. WHETHER RECORD IS OFFERED. Only a verified run may be recorded, and where it may
//      not be the control is REPLACED by a sentence rather than disabled — there is no
//      condition the user could satisfy to revive it.
//   5. WHAT THE TOP BAR'S "Run repo" CONTROL SAYS. It is now the ONLY entry point to the
//      surface — the icon rail's button is gone — so a state it gets wrong is a surface
//      nobody finds. Including the state where it says nothing at all.
//
// And the one the reducer gets wrong silently: the scan-phase events. `reading` was
// emitted for weeks into a `default: return state`, so `thread.scanned` stayed empty and
// the scan trace rendered nothing however long the scan ran. Nothing failed; it just
// wasn't there.
//
// Plus the two things `setupCopy` decides that are just as invisible: that a consent
// approves a STEP ID (the only thing `capture(approve)` accepts), and that a secret never
// reaches the fold-back in plain text.
//
// Both modules are REACT-FREE LEAVES with type-only imports, so esbuild strips the types
// and node's built-in runner executes the real code. This is not a source assertion.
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
const outDir = mkdtempSync(join(tmpdir(), 'setup-thread-test-'))
const SRC = join(here, '../src/pages/DevToolsPage/HowToRunTab')

// The leaves are compiled together and every runtime sibling import is rewritten to the
// compiled file, so a future split inside any of them is caught here rather than silently
// skipped. Both quote styles: esbuild emits double quotes, the source uses single.
function compile(name) {
  const js = transformSync(readFileSync(join(SRC, `${name}.ts`), 'utf8'), { loader: 'ts', format: 'esm' }).code
  writeFileSync(join(outDir, `${name}.mjs`), js.replace(/(['"])\.\/(setupThread|setupAsks|setupCopy|unwatchedCopy|setupConversation)\1/g, "'./$2.mjs'"))
}
for (const m of ['setupThread', 'setupAsks', 'setupCopy', 'unwatchedCopy', 'setupConversation', 'runRepoState']) compile(m)
const T = await import(join(outDir, 'setupThread.mjs'))
const C = await import(join(outDir, 'setupCopy.mjs'))
// Everything this surface says about a run it has NO STREAM FOR. It left `setupCopy` at the
// 500-line ceiling, along the section banner that file already drew round it.
const U = await import(join(outDir, 'unwatchedCopy.mjs'))
const R = await import(join(outDir, 'runRepoState.mjs'))
const V = await import(join(outDir, 'setupConversation.mjs'))

const thread = (over = {}) => ({ ...T.emptyThread(), ...over })
const step = (id, over = {}) => ({ id, state: 'ok', ...over })

// ─── 1. The chip ──────────────────────────────────────────────────────────────

// ─── 2. A refusal and a question are not failures ────────────────────────────

test('refused and needs_you are never painted as failures', () => {
  assert.equal(T.rowTone(step('x', { state: 'failed', refused: true })), 'refused')
  assert.equal(T.rowTone(step('x', { state: 'not_run', needs_you: true })), 'waiting')
  assert.equal(T.rowTone(step('x', { state: 'failed' })), 'failed')
  assert.equal(T.rowTone(step('x')), 'ok')
  assert.equal(T.rowTone(step('x', { state: 'skipped' })), 'skipped')
  assert.equal(T.rowTone(step('x', { state: 'stopped' })), 'skipped')

  // The refusal carries `state: 'failed'` on the wire, and `refused` is what outranks it.
  // Reading the state field first is exactly the bug this asserts against.
  assert.notEqual(T.rowTone(step('x', { state: 'failed', refused: true })), 'failed')
})

test('the trace row for a refusal or a question says so in WORDS, not in colour', () => {
  const t = thread({
    phase: 'failed',
    steps: [
      step('drop', { state: 'failed', refused: true, output: 'dropdb app' }),
      step('ask', { state: 'not_run', needs_you: true, reason: 'it will delete the database' }),
      step('ok', { state: 'ok', duration_s: 64 }),
    ],
  })
  const rows = C.runTraceSteps(t, null)
  assert.match(rows[0].stateSuffix, /refused: varic won’t run this/)
  assert.doesNotMatch(rows[0].stateSuffix, /stopped/, 'a refusal is not a Stop anyone pressed')
  assert.notEqual(rows[0].state, 'failed', 'a refusal is muted, never failed')
  assert.match(rows[1].label, /waiting on you/)
  assert.notEqual(rows[1].state, 'failed')
  assert.equal(rows[2].durationSuffix, '(1m 04s)')
})

// ─── 3. Record ────────────────────────────────────────────────────────────────

test('Record is offered only on a verified run, and is REPLACED — never disabled', () => {
  const verified = T.recordOffer(thread({ verified: true }), false)
  assert.equal(verified.offered, true)
  assert.equal(verified.label, 'Record this setup')
  assert.equal(verified.sentence, '')

  // Everything else replaces the control with a sentence. `offered: false` with a label
  // would be the disabled button this rule exists to forbid.
  for (const t of [
    thread({ verified: false }),
    thread({ verified: false, whyNotRecorded: 'the app never answered' }),
    thread({ phase: 'failed', verified: false }),
  ]) {
    const offer = T.recordOffer(t, false)
    assert.equal(offer.offered, false)
    assert.equal(offer.label, '', 'an unofferable control has no label to press')
    assert.ok(offer.sentence.length > 0, 'and it always says why')
  }

  // Already recorded: the sentence names WHERE it went, and differs by plane.
  assert.match(T.recordOffer(thread({ verified: true }), true, false).sentence, /setup\.varic\.json/)
  assert.match(T.recordOffer(thread({ verified: true }), true, true).sentence, /teammate/)

  // The cloud verb is different, because the consequence is.
  assert.equal(T.recordOffer(thread({ verified: true }), false, true).label, 'Save it for the team')
})

// ─── 4. Every terminal state has something to press ──────────────────────────

// ─── The reducer ──────────────────────────────────────────────────────────────

test('a needs_you frame is not lost because it arrived in the singular', () => {
  // The server emits ONE `ask`; the terminal frame carries `asks`. A reducer that reads
  // only the plural drops every question the executor ever raises mid-run.
  const one = T.applyFrame(T.emptyThread(), {
    kind: 'event', event: 'needs_you', ask: { kind: 'secret', name: 'DATABASE_URL' },
  })
  assert.equal(one.phase, 'needs-you')
  assert.equal(one.asks.length, 1)
  assert.equal(one.asks[0].name, 'DATABASE_URL')

  const many = T.applyFrame(T.emptyThread(), {
    kind: 'event', event: 'needs_you', asks: [{ kind: 'file', name: 'dump.sql' }],
  })
  assert.equal(many.asks.length, 1)
})

test('a step run again later is a second row where it ran, each with its own outcome (owner, 2026-09-28)', () => {
  let s = T.emptyThread()
  s = T.applyFrame(s, { kind: 'event', event: 'step_started', id: 'migrate' })
  s = T.applyFrame(s, { kind: 'event', event: 'step_finished', id: 'migrate', state: 'failed', why: 'no database' })
  s = T.applyFrame(s, { kind: 'event', event: 'step_started', id: 'migrate' })
  s = T.applyFrame(s, { kind: 'event', event: 'step_finished', id: 'migrate', state: 'ok', duration_s: 3 })
  assert.deepEqual(s.steps.map(r => r.state), ['failed', 'ok'], 'started and finished are one row; a re-run is another')
})

test('a refused step is recorded as refused, not merely failed', () => {
  const s = T.applyFrame(T.emptyThread(), {
    kind: 'event', event: 'step_refused', id: 'dropdb', why: 'it deletes data', argv: ['dropdb', 'app'],
  })
  assert.equal(s.steps[0].refused, true)
  assert.equal(T.rowTone(s.steps[0]), 'refused')
  assert.equal(s.steps[0].output, 'dropdb app', 'the command is printed so a person can run it')
})

test('a terminal error frame never claims the run was verified', () => {
  const s = T.applyFrame(thread({ phase: 'running' }), { kind: 'error', detail: 'the pipe died' })
  assert.equal(s.phase, 'failed')
  assert.equal(s.verified, false)
  assert.equal(s.error, 'the pipe died')
})

// ─── Consent ids, and secrets ─────────────────────────────────────────────────

test('a consent approves a STEP ID — the only thing capture(approve) accepts', () => {
  const t = thread({
    phase: 'needs-you',
    steps: [step('run-migrations', { state: 'not_run', needs_you: true, reason: 'it writes to the database' })],
  })
  const qs = V.pendingQuestions(t, null, true)
  assert.equal(qs.length, 1)
  assert.equal(qs[0].kind, 'consent')
  // The evidence line is EARNED: the step's own reason, not a generic warning.
  assert.equal(qs[0].hit.error, 'it writes to the database')

  const yes = V.answerPlan(t, qs, [{ id: qs[0].id, option: 'yes' }]).approve
  assert.deepEqual(yes, ['run-migrations'], 'the id must survive the round trip intact')

  // "No — skip this step and carry on" is not consent, and neither is silence.
  assert.deepEqual(V.answerPlan(t, qs, [{ id: qs[0].id, option: 'no' }]).approve, [])
  assert.deepEqual(V.answerPlan(t, qs, [{ id: qs[0].id }]).approve, [])
})

test('a secret never reaches the fold-back, and never travels as a plain answer', () => {
  const t = thread({ asks: [{ id: 'ask-1', kind: 'secret', name: 'DATABASE_URL', why: 'the app needs a database' }] })
  const qs = V.pendingQuestions(t, null, true)
  assert.equal(qs[0].kind, 'secret')
  assert.match(qs[0].lands_in, /Stays on this machine/)

  const answers = [{ id: qs[0].id, secret: 'postgres://u:hunter2@localhost/app' }]
  const plan = V.answerPlan(t, qs, answers)
  const folded = T.answerThread(t, 'ask-1', plan.answers[0].value)
  assert.equal(folded.folds[0].answer, '••••••••')
  assert.ok(!JSON.stringify(folded).includes('hunter2'), 'the value is nowhere in the thread')
  assert.ok(!JSON.stringify(plan.answers).includes('hunter2'), 'nor in the answer that goes to setup')

  // It is a secret, not a consent: it approves no step.
  assert.deepEqual(plan.approve, [])
  assert.deepEqual(plan.secrets, { DATABASE_URL: 'postgres://u:hunter2@localhost/app' })

  // Cloud makes a different promise about the same value, and says so.
  assert.match(V.pendingQuestions(t, null, false)[0].lands_in, /shared with the team/)
})

// ─── Provenance and the two sheets ────────────────────────────────────────────

test('provenance never says "verified" about a recipe nothing verified', () => {
  const base = { schema_version: 1, system_steps: [], user_steps: [], end_predicate: [] }
  assert.equal(C.provenance(null, true), 'Nothing recorded yet')
  assert.match(C.provenance({ ...base, verified: { status: 'never' } }, true), /^Not verified/)
  assert.match(C.provenance({ ...base, verified: { status: 'failed' } }, true), /^Not verified/)
  assert.match(C.provenance({ ...base, verified: { status: 'ok', by: 'Sam', at: '2026-09-16' } }, true),
    /^Verified on this machine · recorded by Sam · 2026-09-16/)
  assert.match(C.provenance({ ...base, verified: { status: 'ok' } }, false), /Verified in the cage/)
  assert.match(C.provenance({ ...base, verified: { status: 'ok' } }, true, true), /removed just now$/)
})

test('the recheck sheet NAMES what it replaces, and the removal sheet names real things', () => {
  const recipe = {
    schema_version: 1,
    system_steps: [{ id: 'a' }, { id: 'b' }],
    user_steps: [],
    runtime_needs: [{ tool: 'node' }],
    requires: [{ id: 'r1', kind: 'secret', name: 'DATABASE_URL' }],
    end_predicate: [],
    verified: { status: 'ok' },
  }
  const replaced = C.recheckReplaced(recipe)
  assert.deepEqual(replaced, ['the 2 recorded steps', 'the 1 tool it checked for', 'the 1 thing it asks you for'])
  for (const line of replaced) assert.ok(!/resource/i.test(line), 'never the word "resources"')

  const report = {
    steps: [], end_passed: true, end_details: [], verified: true, why_not_verified: '',
    side_effects: [{ what: '2 containers', detail: 'varic-pg-4821, varic-redis-4821' }],
  }
  const targets = C.removalTargets(report, '/Users/sam/work/app')
  assert.ok(targets.some(t => t.includes('/Users/sam/work/app')))
  assert.ok(targets.some(t => t.includes('varic-pg-4821')))
  assert.ok(targets.some(t => /nothing in your own checkout/.test(t)))
})

// ─── The run header ───────────────────────────────────────────────────────────

test('the run header counts against the PLAN, not against what has finished', () => {
  const t = thread({ phase: 'running', plannedSteps: 7, steps: [step('a'), step('b'), step('c')] })
  assert.equal(C.runHeaderLabel(t, 41), 'step 3 of 7 · 41s')
  const done = thread({
    phase: 'done',
    report: { steps: [step('a'), step('b')], end_passed: true, end_details: [], verified: true, why_not_verified: '', side_effects: [] },
  })
  assert.equal(C.runHeaderLabel(done, 252), '2 steps · 4m 12s')
  assert.equal(C.formatSeconds(64), '1m 04s')
  assert.equal(C.durationSuffix(0), undefined, 'no duration is no claim')
})

// ─── The scan-phase events the reducer used to drop ──────────────────────────

test('a `reading` frame is what the scan trace is MADE of', () => {
  // Before this case existed the frame hit `default: return state`, so `scanned` stayed
  // empty, `scanTraceSteps` mapped nothing, and the whole scan turn rendered as blank
  // space for the two minutes a scan takes. No error, no warning — just absent.
  let s = T.emptyThread()
  s = T.applyFrame(s, { kind: 'event', event: 'reading', what: 'package.json' })
  s = T.applyFrame(s, { kind: 'event', event: 'reading', what: 'docker-compose.yml' })
  assert.deepEqual(s.scanned, ['package.json', 'docker-compose.yml'])

  const rows = C.scanTraceSteps(s)
  assert.deepEqual(rows.map(r => r.label), ['package.json', 'docker-compose.yml'])
  assert.ok(rows.every(r => r.state === 'done'))

  // A `reading` frame with nothing to name adds no row rather than an empty one.
  assert.deepEqual(T.applyFrame(s, { kind: 'event', event: 'reading' }).scanned, s.scanned)

  // A big repo is read hundreds of times; the trace keeps the newest window, not all of it.
  let many = T.emptyThread()
  for (let i = 0; i < 50; i++) many = T.applyFrame(many, { kind: 'event', event: 'reading', what: `f${i}` })
  assert.equal(many.scanned.length, 40)
  assert.equal(many.scanned[39], 'f49', 'the newest line is the one that survives')
})

test('`thinking` and `still_working` change the thread NOT AT ALL', () => {
  // They are liveness, not content: `useSetupRun.onFrame` stamps lastActivityAt before the
  // reducer ever sees them. An explicit case says that on purpose, so the next reader does
  // not "fix" the missing branch by inventing a row for it.
  const before = T.applyFrame(T.emptyThread(), { kind: 'event', event: 'reading', what: 'Makefile' })
  for (const event of ['thinking', 'still_working', 'torn_down', 'run_finished', 'fix_repeated']) {
    assert.deepEqual(T.applyFrame(before, { kind: 'event', event, call: 'Read', forcing: 'none' }), before,
      `${event} must not touch the thread`)
  }
})

test('`fix_applied` puts the retry in the trace — a step that took three goes says so', () => {
  let s = T.emptyThread()
  s = T.applyFrame(s, { kind: 'event', event: 'step_started', id: 'install' })
  s = T.applyFrame(s, { kind: 'event', event: 'step_finished', id: 'install', state: 'failed', why: 'no pnpm' })
  s = T.applyFrame(s, { kind: 'event', event: 'fix_applied', action: 'replace_step', id: 'install', attempt: 1 })
  s = T.applyFrame(s, { kind: 'event', event: 'step_finished', id: 'install', state: 'ok', duration_s: 9 })

  assert.equal(s.retries.length, 1)
  assert.deepEqual(s.retries[0], { attempt: 1, action: 'replace_step', at: 1 })

  // In the order it happened: the failure, the retry, then the step that went green.
  const rows = C.runTraceSteps(s, null)
  assert.deepEqual(rows.map(r => r.state), ['failed', 'done', 'done'])
  assert.equal(rows[1].label, 'Adjusted the plan and tried again (attempt 1)')

  // A second fix numbers itself even when the server omits the attempt.
  const two = T.applyFrame(s, { kind: 'event', event: 'fix_applied', action: 'replace_end_predicate' })
  assert.equal(two.retries[1].attempt, 2)

  // No fix, no row: a clean run must not grow a retry line it never earned.
  assert.equal(C.runTraceSteps(T.emptyThread(), null).length, 0)
})

// ─── 5. The top bar's "Run repo" control ─────────────────────────────────────

const status = (over = {}) => ({ supported: true, running: false, recipe: null, ...over })
const recipeWith = (v) => ({ schema_version: 1, system_steps: [], user_steps: [], end_predicate: [], verified: { status: v } })

test('the control renders NOTHING when varic cannot run this project', () => {
  // Cloud, or a local project with no checkout. A permanent red nag about something the
  // user has no way to act on is noise, and this is the decision that says so.
  assert.equal(R.runRepoState(status({ supported: false, reason: 'runs in the cloud' }), thread()).kind, 'hidden')

  // And before the status call lands. A control that flashes green then turns red taught
  // nobody anything.
  assert.equal(R.runRepoState(null, thread()).kind, 'hidden')

  for (const v of [R.runRepoState(null, thread()), R.runRepoState(status({ supported: false }), thread())]) {
    assert.equal(v.label, '')
    assert.equal(v.opens, 'nothing')
  }
})

test('a setup-off project still gets the control — the checkbox never hid the surface', () => {
  // `setup_enabled` unticked at create used to make the server answer `supported: false`,
  // which took this control, the How-to-run page and the capture routes away PERMANENTLY —
  // no UI anywhere could put them back. It decides whether varic tries by itself now, so the
  // server sends the same status any never-set-up local project gets, and the control is
  // there to press.
  const off = R.runRepoState(status({ supported: true, running: false, recipe: null }), thread())
  assert.equal(off.kind, 'never')
  assert.equal(off.label, 'Setup repo')
  assert.equal(off.opens, 'tab')

  // The two states that DO hide it are unchanged, and they are the only two: nothing is
  // loaded yet, and varic cannot run this project from here at all (cloud / no checkout).
  assert.equal(R.runRepoState(null, thread()).kind, 'hidden')
  assert.equal(R.runRepoState(status({ supported: false }), thread()).kind, 'hidden')
})

test('green means RUNNING NOW, not that a recipe file exists', () => {
  // Caught on the first day: a SECOND project pointed at the same repo
  // read the same setup.varic.json, saw verified:ok, and showed a green tick it had never
  // earned. "Somebody once proved this" and "this is working right now" are different
  // facts and must not be the same colour.
  const recorded = status({ recipe: recipeWith('ok'), healthy: false })
  assert.equal(R.runRepoState(recorded, thread()).kind, 'known')
  assert.notEqual(R.runRepoState(recorded, thread()).tone, 'success')
  // The dot is binary — green or red, nothing else. The nuance is in the words: a sentence
  // a person can act on, where a third colour is one they have to interpret.
  assert.equal(R.runRepoState(recorded, thread()).tone, 'danger')
  assert.match(R.runRepoState(recorded, thread()).name, /not running now/)

  const live = status({ recipe: recipeWith('ok'), healthy: true })
  assert.equal(R.runRepoState(live, thread()).kind, 'ready')
  assert.equal(R.runRepoState(live, thread()).tone, 'success')
  assert.equal(R.runRepoState(live, thread()).glyph, 'dot')
  assert.match(R.runRepoState(live, thread()).name, /is running/)
})

test('the control always opens the page, whatever it is showing', () => {
  // It is a button and it opens the thing it names. A control that sometimes navigates and
  // sometimes opens a popover makes the person guess before they press it.
  const all = [
    R.runRepoState(status({ recipe: recipeWith('ok'), healthy: true }), thread()),
    R.runRepoState(status({ recipe: recipeWith('ok'), healthy: false }), thread()),
    R.runRepoState(status(), thread()),
    R.runRepoState(status({ recipe: recipeWith('failed') }), thread()),
    R.runRepoState(status({ running: true }), thread()),
    R.runRepoState(status({ running: true }), thread({ phase: 'needs-you' })),
  ]
  for (const v of all) assert.equal(v.opens, 'tab', `${v.kind} must open the page`)
})

test('all visible states: glyph, words, tone, and where the click goes', () => {
  const verified = R.runRepoState(status({ recipe: recipeWith('ok'), healthy: true }), thread())
  assert.equal(verified.kind, 'ready')
  assert.equal(verified.label, 'Setup repo')
  assert.equal(verified.glyph, 'dot')
  assert.equal(verified.tone, 'success')
  assert.equal(verified.opens, 'tab')
  assert.match(verified.name, /is running/)

  const never = R.runRepoState(status(), thread())
  assert.equal(never.kind, 'never')
  assert.equal(never.label, 'Setup repo')
  assert.equal(never.glyph, 'dot')
  assert.equal(never.tone, 'danger')
  assert.equal(never.opens, 'tab')
  assert.match(never.name, /doesn’t know how to run this project yet/)

  const failed = R.runRepoState(status({ recipe: recipeWith('failed') }), thread())
  assert.equal(failed.kind, 'failed')
  assert.equal(failed.label, 'Setup repo')
  assert.equal(failed.tone, 'danger')
  assert.equal(failed.opens, 'tab')

  const running = R.runRepoState(status({ running: true }), thread())
  assert.equal(running.kind, 'running')
  assert.equal(running.glyph, 'spinner')
  assert.equal(running.tone, 'warning')
  assert.equal(running.opens, 'tab')
  assert.equal(running.label, 'Setup repo', 'the control names one action in every state')

  const needsYou = R.runRepoState(status({ running: true }), thread({ phase: 'needs-you' }))
  assert.equal(needsYou.kind, 'needs-you')
  assert.equal(needsYou.label, 'Setup repo')
  assert.equal(needsYou.glyph, 'dot')
  assert.equal(needsYou.tone, 'warning')
  assert.equal(needsYou.opens, 'tab')
  assert.match(needsYou.name, /waiting for your answer/)
})

test('every visible state carries WORDS, and amber is only ever transient', () => {
  const visible = [
    R.runRepoState(status({ recipe: recipeWith('ok'), healthy: true }), thread()),
    R.runRepoState(status(), thread()),
    R.runRepoState(status({ recipe: recipeWith('failed') }), thread()),
    R.runRepoState(status({ running: true }), thread()),
    R.runRepoState(status({ running: true }), thread({ phase: 'needs-you' })),
  ]
  for (const v of visible) {
    // A coloured tick with no words beside it is colour-only signalling, and a third of
    // the people who look at this bar cannot read it.
    assert.ok(v.label.trim().length > 0, `${v.kind} must say something`)
    assert.ok(v.name.length > 0, `${v.kind} owes an accessible name`)
    // Two shapes only: a dot at rest, a spinner while something happens.
    assert.ok(['dot', 'spinner'].includes(v.glyph), `${v.kind} has an unexpected glyph`)
  }
  // Every state names the same action, so what you clicked and what you got match.
  for (const v of visible) {
    assert.equal(v.label, 'Setup repo', `${v.kind} must name the control`)
  }
  // Amber is reserved: a resting state painted amber is one that never resolves.
  // Amber is reserved for the transient states. Resting now means "not running and not
  // waiting", since every state opens the page.
  for (const v of visible) {
    const resting = !['running', 'needs-you'].includes(v.kind)
    assert.equal(resting && v.tone === 'warning', false, `${v.kind} rests, so it cannot be amber`)
  }

  // "needs you" outranks "running", and both outrank whatever the last run concluded.
  const both = R.runRepoState(status({ running: true, recipe: recipeWith('failed') }), thread({ phase: 'needs-you' }))
  assert.equal(both.kind, 'needs-you')
  // A recorded recipe nothing ever verified is NOT knowledge, and is not painted as it.
  assert.equal(R.runRepoState(status({ recipe: recipeWith('never') }), thread()).kind, 'never')
  // A thread that failed in the tab shows through, even with nothing recorded.
  assert.equal(R.runRepoState(status(), thread({ phase: 'failed' })).kind, 'failed')
})

// ── the deep link ────────────────────────────────────────────────────────────
// Reported from use: pressing "Setup repo" opened the project home page. The control
// navigates to ?tab=setup, and the tab param was validated against the RAIL list — which
// `setup` had just been removed from, because its entry point moved to the top bar. So the
// check failed, the value fell back to the default, and the button silently opened
// something else. A tab is reachable when it has a PANEL, not when it has an icon.
const TABS = await (async () => {
  // tabs.ts lives a directory up from the leaves and imports nothing at runtime, so it
  // compiles on its own.
  const src = join(here, '../src/pages/DevToolsPage/tabs.ts')
  const js = transformSync(readFileSync(src, 'utf8'), { loader: 'ts', format: 'esm' }).code
  writeFileSync(join(outDir, 'tabs.mjs'), js)
  return import(join(outDir, 'tabs.mjs'))
})()

test('setup is reachable by URL even though it has no rail icon', () => {
  assert.ok(TABS.REACHABLE_TABS.includes('setup'), '?tab=setup must resolve to the setup panel')
  assert.ok(!TABS.CAPABILITIES.includes('setup'), 'and it must NOT be back on the rail')
})

test('every rail capability is reachable, and reachable is the superset', () => {
  for (const t of TABS.CAPABILITIES) {
    assert.ok(TABS.REACHABLE_TABS.includes(t), `${t} is on the rail but has no address`)
  }
  assert.ok(TABS.REACHABLE_TABS.length > TABS.CAPABILITIES.length)
})

test('every reachable tab has a label, so none renders a blank rail or title', () => {
  for (const t of TABS.REACHABLE_TABS) {
    assert.ok(TABS.TAB_LABELS[t], `${t} has no label`)
  }
})

test('the scan trace says what it found in the repo, not just the machine', () => {
  // "Checked 16 tools" was the whole trace: the repo scan did real work and showed none of it.
  let s = T.emptyThread()
  s = T.applyFrame(s, { kind: 'event', event: 'scanned', tools: 16, pins: 2, units: 10, specs: 14 })
  const labels = C.scanTraceSteps(s).map(r => r.label)

  assert.ok(labels.some(l => l.includes('10 runnable folders')), labels.join(' | '))
  assert.ok(labels.some(l => l.includes('14 things the project already says')), labels.join(' | '))
  assert.ok(labels.some(l => l.includes('16 tools')), labels.join(' | '))
})

test('a refused plan that is being retried is not painted as failed', () => {
  // The validator knows exactly what is wrong and the model gets one go at fixing it. Showing
  // red in between tells the person it is over when it is not.
  let s = T.emptyThread()
  s = T.applyFrame(s, { kind: 'event', event: 'plan_rejected', problems: ['steps[1] uses ${app_url}'], retrying: true })

  assert.equal(s.phase, 'planning')
  assert.deepEqual(s.rejected, ['steps[1] uses ${app_url}'])

  s = T.applyFrame(s, { kind: 'event', event: 'plan_corrected', steps: 3 })
  assert.equal(s.phase, 'planning')
  assert.deepEqual(s.rejected, [])
})

test('a refusal with no retry left is still a failure', () => {
  let s = T.emptyThread()
  s = T.applyFrame(s, { kind: 'event', event: 'plan_rejected', problems: ['still broken'], retrying: false })

  assert.equal(s.phase, 'failed')
  assert.deepEqual(s.rejected, ['still broken'])
})

test('a v2 done frame carries the runbook and never rounds partial into verified', () => {
  // PARTIAL means it came up on a value the agent MADE UP. Two surfaces have already shipped
  // the "it answered, so it works" lie; the reducer must not be the third.
  let s = T.emptyThread()
  s = T.applyFrame(s, {
    kind: 'done',
    verified: false,
    partial: true,
    why_partial: 'It starts, but API_URL had to be made up.',
    runbook: '# Runbook\n\nsteps',
    app_url: 'http://localhost:4000',
    invented: [{ name: 'API_URL', why: 'no backend present' }],
    report: { steps: [], end_details: [], end_passed: false, verified: false },
  })

  assert.equal(s.verified, false)
  assert.equal(s.partial, true)
  assert.match(s.whyPartial, /made up/)
  assert.equal(s.invented.length, 1)
  assert.ok(s.runbook.startsWith('# Runbook'))
  assert.equal(s.appUrl, 'http://localhost:4000')
})

test('a verified v2 run is not marked partial and invents nothing', () => {
  let s = T.emptyThread()
  s = T.applyFrame(s, {
    kind: 'done',
    verified: true,
    runbook: '# Runbook',
    report: { steps: [], end_details: [{ passed: true, detail: 'answered' }], end_passed: true, verified: true },
  })

  assert.equal(s.verified, true)
  assert.equal(s.partial, false)
  assert.deepEqual(s.invented, [])
})

test('a liveness-only end check is carried through so the person is told', () => {
  let s = T.emptyThread()
  s = T.applyFrame(s, {
    kind: 'done',
    verified: true,
    runbook: '# R',
    weak_check: 'the only check is a liveness route',
    report: { steps: [], end_details: [], end_passed: true, verified: true },
  })

  assert.match(s.weakCheck, /liveness/)
})

test('blocked is carried as its own state, not as a failure to retry', () => {
  // The blind sweep: a repo needing Node 22 on a Node 20 machine. The agent found the answer;
  // reporting it as "the answer was refused" threw away the only useful thing in the run.
  let s = T.emptyThread()
  s = T.applyFrame(s, {
    kind: 'done',
    verified: false,
    runbook: '# Runbook',
    blocked_by: 'needs Node 22.22.3; this machine has 20.19.3',
    why_not_recorded: 'needs Node 22.22.3; this machine has 20.19.3',
    report: { steps: [], end_details: [], end_passed: false, verified: false },
  })

  assert.match(s.blockedBy, /Node 22/)
  assert.equal(s.verified, false)
  assert.equal(s.partial, false)
  assert.ok(s.runbook.startsWith('# Runbook'))
})

test('the raw commands reach the thread, not just the display rows', () => {
  // The cache needs argv. `report.steps` are rows a human reads — id, state, reason — and
  // sending those instead of the commands made replay impossible from the button.
  let s = T.emptyThread()
  s = T.applyFrame(s, {
    kind: 'done',
    verified: true,
    runbook: '# R',
    commands: [{ argv: ['npm', 'ci'], verdict: 'run', exit_code: 0 }],
    report: { steps: [{ id: 'npm ci', state: 'ok', reason: 'exit 0' }], end_details: [], end_passed: true, verified: true },
  })

  assert.equal(s.commands.length, 1)
  assert.deepEqual(s.commands[0].argv, ['npm', 'ci'])
  assert.equal(s.steps[0].id, 'npm ci')
})

test('a v2 permission ask can actually be approved', () => {
  // The whole reason a v2 run could never get past its first question: approvedIds derived
  // the token by stripping a prefix only v1 consents carry, so "yes" sent an empty list and
  // the server refused the same command for ever.
  let s = T.emptyThread()
  s = T.applyFrame(s, {
    kind: 'event',
    event: 'needs_you',
    ask: { kind: 'permission', name: 'docker compose up', why: 'changes this machine' },
  })
  const qs = V.pendingQuestions(s, null, true)
  const consent = qs.find(q => q.kind === 'consent')
  assert.ok(consent, 'the ask became a question')

  const approved = V.answerPlan(s, qs, [{ id: consent.id, option: 'yes' }]).approve
  assert.deepEqual(approved, ['docker compose up'])
})

test('a terminal frame carrying no asks leaves the pending one alone', () => {
  let s = T.emptyThread()
  s = T.applyFrame(s, {
    kind: 'event',
    event: 'needs_you',
    ask: { kind: 'secret', name: 'API_KEY', why: 'needed' },
  })
  assert.equal(s.asks.length, 1)

  s = T.applyFrame(s, { kind: 'done', verified: false, asks: [], report: null })
  assert.equal(s.asks.length, 1, 'an empty asks array is not an answer')
  assert.equal(s.asks[0].name, 'API_KEY')
})

// ─── 5. A teammate on a fresh clone ──────────────────────────────────────────
//
// The feature exists so one person proves how a project runs and everybody else rides free.
// v2 records a RUNBOOK and leaves `recipe` null, so a control keyed off the recipe told a
// teammate holding a committed, working recipe that varic had never heard of their project.
// It shipped green because every test here described the v1 shape.

test('the bar says varic knows this project when a runbook came with the repo', () => {
  const view = R.runRepoState(status({ runbook: '# How to run\n\nnpm ci', healthy: true }), thread())
  assert.equal(view.kind, 'ready')
  assert.match(view.name, /running/)
})

test('a runbook that is not answering right now is known, not unknown', () => {
  // "varic knows how to run this, but it is not running" -- a different sentence from
  // "varic doesn't know how to run this project yet", and the difference is the whole point.
  const view = R.runRepoState(status({ runbook: '# How to run', healthy: false }), thread())
  assert.equal(view.kind, 'known')
  assert.match(view.name, /not running now/)
})

test('a project with neither recipe nor runbook is still reported as unknown', () => {
  assert.equal(R.runRepoState(status(), thread()).kind, 'never')
})

test('a live run still outranks whatever is committed in the repo', () => {
  // Order is the decision: "it needs you right now" beats "there is a recipe on disk".
  const view = R.runRepoState(status({ runbook: '# How to run' }), thread({ phase: 'needs-you' }))
  assert.equal(view.kind, 'needs-you')
})

// ─── 6. The three things a run leaves behind ─────────────────────────────────
//
// Found by an adversarial read of the PR, and each one is a state the surface gets STUCK
// in: a question nobody can dismiss, an offer that never turns into "done", and a Stop
// that deletes the evidence.

test('a run that verified clears the question it got past, and a failed one does not', () => {
  // The repro: the run asks permission, the person types a CORRECTION instead of answering
  // it, the corrected run comes up green — and the question is still on screen, because the
  // terminal frame could never clear `asks` and `correct()` deliberately keeps them.
  let s = T.applyFrame(T.emptyThread(), {
    kind: 'event',
    event: 'needs_you',
    ask: { kind: 'permission', name: 'docker compose up', why: 'changes this machine' },
  })
  assert.equal(s.asks.length, 1)

  const verified = T.applyFrame(s, {
    kind: 'done',
    verified: true,
    asks: [],
    runbook: '# Runbook',
    report: { steps: [], end_details: [], end_passed: true, verified: true },
  })
  assert.deepEqual(verified.asks, [], 'a verified run got past whatever it asked for')
  assert.equal(V.pendingQuestions(verified, null, true).length, 0, 'so nothing is still asked')

  // And the behaviour this must NOT undo: an unverified terminal frame's empty `asks` is
  // not an answer. The run stopped, possibly ON the question, and it stays.
  const failed = T.applyFrame(s, { kind: 'done', verified: false, asks: [], report: null })
  assert.equal(failed.asks.length, 1, 'an empty asks array is still not an answer')
  assert.equal(failed.asks[0].name, 'docker compose up')

  // A terminal frame that CARRIES asks still replaces them, verified or not.
  const carried = T.applyFrame(s, {
    kind: 'done',
    verified: true,
    asks: [{ kind: 'secret', name: 'API_KEY', why: 'needed' }],
    report: { steps: [], end_details: [], end_passed: true, verified: true },
  })
  assert.equal(carried.asks.length, 1)
  assert.equal(carried.asks[0].name, 'API_KEY')
})

test('a v2 project that has been recorded counts as recorded', () => {
  // Keyed off the recipe alone this was false for every v2 project ever saved — v2 writes a
  // RUNBOOK and leaves `recipe` null — so "Record this setup" kept being offered after a
  // successful save, and pressing it again re-posted the run and rewrote the files.
  assert.equal(T.isRecorded(status({ runbook: '# How to run\n\nnpm ci' })), true)
  assert.equal(T.isRecorded(status({ recipe: {} })), true)
  assert.equal(T.isRecorded(status()), false)
  assert.equal(T.isRecorded(null), false)

  // What the card then says: the offer is REPLACED by where it went, never re-offered.
  const saved = T.recordOffer(thread({ verified: true }), T.isRecorded(status({ runbook: '# R' })))
  assert.equal(saved.offered, false)
  assert.ok(saved.sentence.length > 0)
})

test('stopping leaves the transcript on screen and says it was stopped', () => {
  // Stop unmounted the thread it was drawn inside — the phase went to `idle` and `idle` is
  // the one phase the view refuses to render — so the whole record vanished and the person
  // was told nothing. The error string meant to explain it was unreachable.
  const running = thread({
    phase: 'running',
    steps: [step('install'), step('migrate', { state: 'not_run' })],
    scanned: ['package.json'],
  })
  assert.equal(T.threadVisible(running), true)

  const stopped = T.stopThread(running)
  assert.equal(stopped.stopped, true, 'the thread knows it was stopped')
  assert.equal(T.threadVisible(stopped), true, 'so the transcript is still rendered')
  assert.deepEqual(stopped.steps, running.steps, 'and every row it already produced is still there')
  assert.deepEqual(stopped.scanned, running.scanned)

  // Not a failure: stopping is a decision, and painting it red makes a recorded recipe read
  // as broken on the surface the person just asked to stop looking at.
  assert.notEqual(stopped.phase, 'failed')
  assert.equal(T.threadVisible(T.emptyThread()), false, 'an untouched thread still renders nothing')
})

// ── Work this tab did not start ──────────────────────────────────────────────────────────
//
// A capture runs whether or not this page is open, so the surface has to describe two things
// it has no stream for: one going on now, and one that already ended having recorded nothing.
// Every sentence below is a claim about a run NOBODY WATCHED, which makes each of them
// unfalsifiable from the screen — the whole reason they are asserted here.

// The sentences the SERVER can actually send about a run that produced nothing, copied from
// where it writes them: `setup_session.STOPPED` and `setup_autostart.why_not_auto`, both in
// services/orchestrator/. A fixture that invents its own wording tests this file against
// itself — these two carried RETIRED strings ("…because the page was closed.", "The 'work out
// how to run it' box was off…") through a green 52/52 run, because sample data is not an
// assertion and nothing goes red when the sample is fiction. Nothing enforces the match
// either: if the orchestrator's constants change, these change by hand.
const STOPPED_REASON = 'Varic stopped setting this project up because you pressed Stop.'
const BOX_OFF_REASON =
  'The "Set up how to run this project" box was off when this project was created.'

const attempt = (over = {}) => ({ state: 'failed', reason: 'The project never reached a working state on this machine.', at: '2026-09-22T11:00:00Z', origin: 'auto', ...over })
const NOW = Date.parse('2026-09-22T12:00:00Z')

test('an unwatched attempt promises no transcript, because there is none', () => {
  // THE ONE SENTENCE THAT CANNOT BE DROPPED. varic keeps no frames past the connection they
  // were written for, so any "watch it" or "view log" affordance would point at a page that
  // cannot exist — and a person hunting for one is the second-worst outcome of this feature.
  assert.match(U.NO_TRANSCRIPT, /nothing from that run was kept/)
})

test('how long ago is said in MINUTES, never in seconds', () => {
  // A second-ticking counter beside zero visible progress reads as a stall meter, which is
  // the one thing a capture in flight is not.
  const t = (iso) => U.agoPhrase(iso, NOW)
  assert.equal(t('2026-09-22T11:59:30Z'), 'just now')
  assert.equal(t('2026-09-22T11:59:01Z'), 'just now')
  assert.equal(t('2026-09-22T11:59:00Z'), '1 minute ago')
  assert.equal(t('2026-09-22T11:58:00Z'), '2 minutes ago')
  assert.equal(t('2026-09-22T11:01:00Z'), '59 minutes ago')
  assert.equal(t('2026-09-22T11:00:00Z'), '1 hour ago')
  assert.equal(t('2026-09-21T13:00:00Z'), '23 hours ago')
  assert.equal(t('2026-09-21T12:00:00Z'), 'yesterday')
  assert.equal(t('2026-09-20T13:00:00Z'), 'yesterday')
  assert.equal(t('2026-09-20T12:00:00Z'), 'on 20 Sep')

  // Nothing said is better than a fabricated timestamp.
  assert.equal(t(undefined), '')
  assert.equal(t(''), '')
  assert.equal(t('not a date'), '')
})

test('the last attempt states the run’s OWN words, verbatim, as their own sentence', () => {
  // The reason is the only thing anyone will ever learn about that run, and the orchestrator
  // guarantees it is a whole sentence precisely so this never reformats one. Splicing it
  // after an em dash — the shape the design spec asked for — would double the punctuation.
  const a = attempt({ reason: 'It needed your say-so to run `docker compose up`.' })
  const line = U.lastAttemptLine(a, NOW)
  assert.ok(line.includes(a.reason), `the run's own words are missing: ${line}`)
  assert.ok(line.includes(U.NO_TRANSCRIPT), 'a run that happened must say nothing was kept')
  assert.match(line, /^Varic tried this on its own 1 hour ago\./)

  // Who ran it, in words, because "you ran this" and "varic ran this" call for different
  // things next — and an attempt nobody made is the one people ask about.
  assert.match(U.lastAttemptLine(attempt({ origin: 'manual' }), NOW), /^You ran this 1 hour ago\./)
  // '' is a row from before origin was recorded, and only the button wrote those.
  assert.match(U.lastAttemptLine(attempt({ origin: '' }), NOW), /^You ran this /)

})

test('a stop is something the PERSON did, whoever started the run', () => {
  // Only a press on Stop can produce this state now — a closed tab, a switched DevTools tab
  // and a sleeping laptop all leave the run going. So the head clause is theirs, even on
  // varic's own auto-try (`attempt()` is origin 'auto'), and it is not a failure.
  const stopped = U.lastAttemptLine(attempt({ state: 'stopped', reason: STOPPED_REASON }), NOW)
  assert.match(stopped, /^You stopped this 1 hour ago\./)
  assert.doesNotMatch(stopped, /tried this on its own/)

  // It happened, so it still has nothing kept.
  assert.ok(stopped.includes(U.NO_TRANSCRIPT))

  // And it is said ONCE. This is the one stored reason that is dropped rather than rendered:
  // `stopped` is always written with that one constant, and it says "because you pressed
  // Stop" — which is the sentence the head clause has just said.
  assert.ok(!stopped.includes(STOPPED_REASON), 'the head clause already said this')
  assert.equal(U.lastAttemptTone(attempt({ state: 'stopped' })), 'muted')
})

test('a skip is not a failure, and is never dated or painted red', () => {
  const skipped = attempt({ state: 'skipped', reason: BOX_OFF_REASON })
  const line = U.lastAttemptLine(skipped, NOW)

  // NO ago phrase. Nothing happened, so "1 hour ago" would date an event that never occurred.
  assert.equal(line, `Varic didn’t try this. ${skipped.reason}`)
  assert.doesNotMatch(line, /ago/)

  // And NO "nothing was kept": there was no run, so there is nothing to say was not kept.
  assert.ok(!line.includes(U.NO_TRANSCRIPT), 'a skip has no run to have kept anything from')

  // setupCopy's standing law, applied here: a refusal, a question and a choice are not
  // failures, and painting any of them red says "you broke it" about something nobody broke.
  assert.notEqual(U.lastAttemptTone(skipped), 'danger')
  assert.equal(U.lastAttemptTone(attempt({ state: 'stopped' })), 'muted')
  assert.equal(U.lastAttemptTone(attempt({ state: 'failed' })), 'danger')
  assert.equal(U.lastAttemptTone(attempt({ state: 'what-is-this' })), 'muted')
  assert.equal(U.lastAttemptTone(undefined), 'muted')
})

test('a successful attempt, and a live one, say nothing on the off-card', () => {
  // `done` means a runbook exists, and then the card is not on screen at all — but the leaf
  // must not depend on that, because "varic doesn't know how to run this · varic tried this
  // and it worked" is the one pair of sentences this surface can never show together.
  assert.equal(U.lastAttemptLine(attempt({ state: 'done', reason: '' }), NOW), '')
  // `running` belongs to the running card above it, not to a line about the LAST attempt.
  assert.equal(U.lastAttemptLine(attempt({ state: 'running' }), NOW), '')
  assert.equal(U.lastAttemptLine(undefined, NOW), '')

  // A reason the server did not send leaves the head clause standing on its own.
  assert.equal(U.lastAttemptLine(attempt({ reason: '' }), NOW), `Varic tried this on its own 1 hour ago. ${U.NO_TRANSCRIPT}`)
})

test('a Stop that never reached the server says so, and never looks stopped', () => {
  // Aborting the stream stops NOTHING now, so a Stop whose POST failed must not leave a page
  // that reads as stopped: the run is still going and still spending, and the only honest
  // thing left is to say so and offer the press again.
  assert.match(U.STOP_FAILED, /still going/)
  assert.match(U.STOP_FAILED, /Try Stop again/)
})

test('nothing this surface says claims a closed page stops a run', () => {
  // THE SEMANTICS INVERTED. Leaving the page — another tab, a closed window, a wi-fi blip, a
  // lid — keeps the capture going, and a run that verifies with nobody watching records
  // itself. Every sentence written against the old behaviour is now false, and a false
  // sentence about something that spends money is the expensive kind of false.
  const every = [
    U.NO_TRANSCRIPT, U.STOP_FAILED, U.STOPPING_NOTE,
    U.lastAttemptLine(attempt({ state: 'stopped', reason: STOPPED_REASON }), NOW),
    U.lastAttemptLine(attempt({ state: 'skipped', reason: BOX_OFF_REASON }), NOW),
    U.lastAttemptLine(attempt(), NOW),
  ]
  // No line anywhere may take the demand's shape: a page that must stay open, a run the
  // closing of it ended.
  for (const line of every) {
    assert.doesNotMatch(line, /closed the page|page was closed|closing this page/i, line)
    assert.doesNotMatch(line, /stay on|keep this page|leave this page open|before you leave/i, line)
    assert.doesNotMatch(line, /don.t (close|leave|navigate|switch)/i, line)
  }
})

test('the top bar splits the SENTENCE on an auto run, and nothing else', () => {
  // A 'running-auto' KIND would ripple into every exhaustive switch over RunRepoKind to buy
  // one string and zero behaviours. Same spinner, same amber, same page behind it.
  const auto = R.runRepoState(status({ running: true, running_origin: 'auto' }), thread())
  const manual = R.runRepoState(status({ running: true, running_origin: 'manual' }), thread())

  assert.match(auto.name, /on its own/)
  assert.equal(manual.name, 'Setup repo — setting up, in progress')
  assert.notEqual(auto.name, manual.name)

  for (const k of ['kind', 'glyph', 'tone', 'opens', 'label']) {
    assert.equal(auto[k], manual[k], `${k} must not split on who started the run`)
  }
  assert.equal(auto.kind, 'running')
  assert.equal(auto.glyph, 'spinner')
  assert.equal(auto.tone, 'warning')

  // No origin on the wire is the manual sentence, not a third one.
  assert.equal(R.runRepoState(status({ running: true }), thread()).name, manual.name)

  // And a run that needs an answer still outranks it: order is the decision.
  assert.equal(R.runRepoState(status({ running: true, running_origin: 'auto' }), thread({ phase: 'needs-you' })).kind, 'needs-you')
})

test('once a runbook exists, who started the run is dead information', () => {
  // Origin appears in exactly two places. A provenance line, a chip or a success meta that
  // carried it would be telling a person about a run whose ARTIFACT is already in front of
  // them — and the artifact is what they came for.
  const recipe = recipeWith('ok')
  recipe.verified.at = '2026-09-22T10:00:00Z'
  for (const s of [C.provenance(recipe, true), C.successMeta({ steps: [], end_details: [], end_passed: true, verified: true }, recipe)]) {
    assert.doesNotMatch(s, /on its own/)
    assert.doesNotMatch(s, /\bauto\b/)
  }
})
