// Auto / Manual and how a run that went on by itself reads (R439): the words for the control
// and the box, a card Auto answered, a card closed unanswered, a command Auto ran, a partial
// that is not about made-up values, Varic's stop report, a named cause, the test login.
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
const outDir = mkdtempSync(join(tmpdir(), 'setup-autonomy-test-'))
const SRC = join(here, '../src/pages/DevToolsPage/HowToRunTab')

const LEAVES = ['setupThread', 'setupAsks', 'setupCopy', 'unwatchedCopy', 'setupConversation', 'setupAutonomyCopy']
for (const m of LEAVES) {
  const js = transformSync(readFileSync(join(SRC, `${m}.ts`), 'utf8'), { loader: 'ts', format: 'esm' }).code
  writeFileSync(join(outDir, `${m}.mjs`), js.replace(new RegExp(`(['"])\\./(${LEAVES.join('|')})\\1`, 'g'), "'./$2.mjs'"))
}
const T = await import(join(outDir, 'setupThread.mjs'))
const C = await import(join(outDir, 'setupCopy.mjs'))
const V = await import(join(outDir, 'setupConversation.mjs'))
const A = await import(join(outDir, 'setupAutonomyCopy.mjs'))

const PERM = { id: 'ask-a-1', kind: 'permission', name: 'docker compose up', key: 'containers', question: 'Start containers?' }
const ev = (event, more = {}) => ({ kind: 'event', event, ...more })

test('the control: Manual first, a hint per mode, a sentence per switch and per failed switch', () => {
  assert.deepEqual(A.AUTONOMY_ITEMS.map(i => i.value), ['manual', 'auto'])
  assert.equal(A.AUTONOMY_LABEL, 'How much setup asks')
  assert.match(A.AUTONOMY_HINT.auto, /Still asks before deleting data and for secrets/)
  assert.equal(A.autonomyAnnounce('auto'), 'Auto on — setup won’t ask except before deleting data.')
  assert.equal(A.autonomyFailed('auto'), 'Couldn’t switch to Auto — still Manual.')
  assert.equal(A.autonomyFailed('manual'), 'Couldn’t switch to Manual — still Auto.')
  assert.equal(A.autonomyOf(undefined), 'manual')
  assert.equal(A.BOX_AUTONOMY_LINE, undefined)
})

test('the tooltip is worded per plane: a box names its safety check, this Mac its machine', () => {
  assert.match(A.autonomyHint('manual', true), /touches your machine/)
  assert.match(A.autonomyHint('manual', false), /deleting data, for secrets, and before any step the worker’s safety check holds back/)
  assert.doesNotMatch(A.autonomyHint('manual', false), /your machine/)
  assert.match(A.autonomyHint('auto', false), /Still asks before deleting data and for secrets/)
})

test('a card Auto answered folds back as "Yes (Auto)", not as Allow', () => {
  let s = T.applyFrame(T.emptyThread(), ev('needs_you', { ask: PERM }))
  s = T.applyFrame(s, ev('answered', { id: PERM.id, value: 'yes (Auto)' }))
  assert.equal(s.folds[0].answer, 'Yes (Auto)')
  assert.deepEqual(s.asks, [])
})

test('a registry login card: Allow / Don’t, recommended only when the server says yes', () => {
  const LOGIN = {
    id: 'ask-a-2', kind: 'permission', name: 'registry-login:npm', key: 'registry-login:npm',
    question: 'This project needs your private package login (`~/.npmrc`). Let setup use it for this run?',
    why: 'npm error code E401', recommended: 'yes',
  }
  const asked = (ask) => V.pendingQuestions(T.applyFrame(T.emptyThread(), ev('needs_you', { ask })), null, true)[0]
  const proved = asked(LOGIN)
  assert.equal(proved.text, LOGIN.question)
  assert.deepEqual(proved.options.map(o => [o.label, o.recommended]), [['Allow', true], ['Don’t', false]])
  const unproved = asked({ ...LOGIN, recommended: '' })
  assert.deepEqual(unproved.options.map(o => o.recommended), [false, false])
  // Any other permission still recommends Allow by default.
  assert.equal(asked(PERM).options[0].recommended, true)
  let s = T.applyFrame(T.emptyThread(), ev('needs_you', { ask: LOGIN }))
  s = T.applyFrame(s, ev('answered', { id: LOGIN.id, value: 'no' }))
  assert.equal(s.folds[0].answer, 'Don’t')
})

test('a card closed unanswered is counted, never waiting, and a new message clears it', () => {
  let s = T.applyFrame(T.emptyThread(), ev('needs_you', { ask: PERM }))
  s = T.applyFrame(s, ev('ask_closed', { id: PERM.id, why: 'finished' }))
  assert.equal(s.closedAsks, 1)
  assert.notEqual(V.statusBadge(s, true)?.label, 'Waiting for your answer')
  assert.equal(A.CLOSED_ASK, 'Closed — setup finished before this was answered.')
  assert.equal(A.CLOSED_ASK_STOPPED, 'Closed — setup was stopped before this was answered.')
  s = T.applyFrame(s, ev('you_said', { text: 'again' }))
  assert.equal(s.closedAsks, 0)
})

test('a command Auto ran is tagged on its own trace row, and survives a reload', () => {
  let s = T.applyFrame(T.emptyThread(), ev('auto_allowed', { name: 'docker compose up -d', key: 'containers' }))
  s = T.applyFrame(s, ev('step_started', { id: 'docker compose up -d' }))
  s = T.applyFrame(s, ev('step_finished', { id: 'docker compose up -d', state: 'ok' }))
  s = { ...s, phase: 'done' }
  const [row] = C.runTraceSteps(s, null)
  assert.match(row.label, /— ran without asking \(Auto\)$/)
  const reloaded = V.threadFromStatus({
    supported: true, recipe: null, state: 'done',
    transcript: [{ kind: 'auto', name: 'docker compose up -d', key: 'containers' }, { kind: 'step', id: 'docker compose up -d', state: 'ok' }],
  })
  assert.equal(reloaded.autoAllowed.length, 1)
})

test('a partial about a part that never ran is not called made-up values', () => {
  const why = 'It starts, but `docker compose up -d` never ran, so what it starts isn\'t running.'
  const line = V.verdictLine({ verified: false, partial: true, blockedBy: '', whyPartial: why }, true)
  assert.doesNotMatch(line, /made up/)
  assert.match(line, /never ran/)
  assert.equal(V.verdictLine({ verified: false, partial: true, blockedBy: '' }, true), 'Partly verified: some values were made up')
  assert.ok(A.partlyUp(why))
  assert.equal(A.PARTIAL_TITLE, 'It starts — but not all of it')
  assert.match(A.partialBody(why), /^Not up: `docker compose up -d` never ran.*Nothing is saved\.$/)
  assert.ok(!A.partlyUp('It starts, but API_URL had to be made up, so nothing that depends on it was tested.'))
})

test('Varic’s stop report: the title counts tries and minutes, the detail lists each try and the one thing', () => {
  const r = { why: 'x', failed: '`docker compose up`: disk full', tried: ['a', 'b', 'c'], you_do: 'Free space.', step: 'docker compose up', tries: 3, minutes: 7 }
  assert.equal(A.stopTitle(r), 'Setup stopped — 3 tries on docker compose up, 7 min used')
  assert.equal(A.stopDetail(r), '`docker compose up`: disk full\nTried:\n- a\n- b\n- c\nYou do: Free space.')
  assert.equal(A.STOP_CAPTION, 'It stops here so it doesn’t loop.')
})

test('a named stop (R745): cause, how production does it, what differs here, and one question', () => {
  const r = {
    kind: 'blocked', why: 'soundfile needs libsndfile', failed: '`pip install -r requirements.txt`: sndfile library not found',
    cause: 'soundfile needs libsndfile', production: '`python:3.11-slim` (`Dockerfile`)',
    differs: ['production runs on amd64; this machine is arm64', 'production installs system packages Varic does not install here: libsndfile1 (`Aptfile`)'],
    question: 'How do you run this locally?', options: ['docker compose up', 'By hand: tell me the steps'],
    tried: [], you_do: 'How do you run this locally? (a) docker compose up (b) By hand: tell me the steps',
  }
  assert.equal(A.stopTitle(r), 'Setup can’t finish this here')
  assert.equal(A.stopDetail(r), [
    '`pip install -r requirements.txt`: sndfile library not found',
    'Why: soundfile needs libsndfile',
    'Production: `python:3.11-slim` (`Dockerfile`)',
    'Different here:',
    '- production runs on amd64; this machine is arm64',
    '- production installs system packages Varic does not install here: libsndfile1 (`Aptfile`)',
    'You do: How do you run this locally? (a) docker compose up (b) By hand: tell me the steps',
  ].join('\n'))
  assert.equal(A.stopCaption(r), undefined)
  assert.equal(A.stopCaption({ ...r, kind: 'limit' }), A.STOP_CAPTION)
  assert.equal(A.stopCaption({ why: 'x', failed: 'y', tried: [], you_do: 'z' }), A.STOP_CAPTION)
})

test('a named cause reads as prose: a fact ends on a period, a fix on what setup does', () => {
  assert.equal(T.diagnosisLine({ cls: 'daemon_down', message: 'Docker isn\'t running.' }), 'Docker isn’t running — starting it.')
  assert.equal(
    T.diagnosisLine({ cls: 'disk_full', message: 'Out of disk space: Docker\'s disk is full -- 58.0 GB used, 46.0 GB of it reclaimable.' }),
    'Out of disk space: Docker\'s disk is full — 58.0 GB used, 46.0 GB of it reclaimable.',
  )
})

test('a runbook already saved is not offered for saving again when the page reopens', () => {
  const runbook = '# Run it\n\nnpm ci\n'
  const status = { runbook: '# Run it\n\nnpm ci', runbook_path: '/repo/.varic/SETUP.md', healthy: true }
  assert.deepEqual(V.savedAs(runbook, status), { path: '/repo/.varic/SETUP.md', healthy: true })
  // A newer run's different runbook is not the saved one: Save stays on offer.
  assert.equal(V.savedAs('# Run it\n\npnpm i\n', status), null)
  assert.equal(V.savedAs(runbook, { runbook: '', runbook_path: '' }), null)
  assert.equal(V.savedAs(runbook, null), null)
})

test('a runbook the backend keeps as its own row is never offered a file to save to', () => {
  const runbook = '# Run it\n\nnpm ci\n'
  const here = { runbook: '# Run it\n\nnpm ci', runbook_path: '', where: { where: 'this machine' } }
  assert.equal(C.keptInApp(runbook, here), 'Saved in Varic on this computer. Nothing is written into your folder.')
  assert.equal(C.keptInApp(runbook, { ...here, where: { where: 'cage' } }), 'Saved with the project')
  // Not kept yet, a different runbook, or a plane that names a file (the orchestrator): no claim.
  assert.equal(C.keptInApp(runbook, { runbook: '', runbook_path: '' }), '')
  assert.equal(C.keptInApp('# other', here), '')
  assert.equal(C.keptInApp(runbook, { runbook, runbook_path: '/repo/.varic/SETUP.md' }), '')
  assert.equal(C.keptInApp(runbook, { runbook }), '')
  assert.equal(C.keptInApp(runbook, null), '')
})

test('verified earlier but down now never reads as running', () => {
  const s = T.applyFrame(T.emptyThread(), ev('done', { frame: { kind: 'done', verified: false, down_now: true } }))
  assert.equal(s.downNow, true)
  assert.equal(V.verdictLine(s, true), 'It worked earlier. It isn’t running now')
})

test('a service that exited is a part that is not up', () => {
  assert.ok(A.partlyUp('It starts, but `python manage.py runserver` exited (code 1).'))
})

test('the runbook’s test login is found by name, and only its name is ever shown', () => {
  assert.ok(A.hasTestLogin('# Run\n\nTest login: `$SETUP_TEST_USER` (password saved as the project secret `SETUP_TEST_PASSWORD`)'))
  assert.ok(!A.hasTestLogin('# Run\n'))
  assert.equal(A.TEST_LOGIN_NOTE, 'Password saved as project secret SETUP_TEST_PASSWORD.')
})
