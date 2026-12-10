// Setup's conversation, Run 2 on a real laptop (2026-09-28): what a person saw wrong.
//
//   · a question with nothing chosen was sent as "no" — Send waits for every answer now, and
//     nothing chosen is never a refusal
//   · a new question arriving never moves the page under the cursor
//   · a verified runbook that was not saved survives a Stop or a quit, and Save is offered again
//   · a run the app was closed under says so, not "You stopped setup"
//   · a result mid-conversation never re-asks refused commands as dead "Go ahead and try" cards
//   · permission cards render `code` and "--" properly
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
const require = createRequire(import.meta.url)
const { transformSync } = require('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'setup-run2-'))
const TAB = join(here, '../src/pages/DevToolsPage/HowToRunTab')
const CHAT = join(here, '../src/pages/DevToolsPage/ChatTab')
const ts = (dir, f) => transformSync(readFileSync(join(dir, f), 'utf8'), { loader: 'ts', format: 'esm' }).code

writeFileSync(join(outDir, 'react_stub.mjs'), 'export const useCallback = f => f\nexport const useMemo = f => f()\n')
writeFileSync(join(outDir, 'ui_stub.mjs'), 'export const toaster = { create() {} }\n')
const LEAVES = ['setupThread', 'setupAsks', 'setupCopy', 'unwatchedCopy', 'setupConversation']
for (const m of LEAVES) {
  writeFileSync(join(outDir, `${m}.mjs`), ts(TAB, `${m}.ts`)
    .replace(new RegExp(`(['"])\\./(${LEAVES.join('|')})\\1`, 'g'), "'./$2.mjs'")
    .replace(/(['"])react\1/g, "'./react_stub.mjs'")
    .replace(/(['"])@varic\/ui\1/g, "'./ui_stub.mjs'"))
}
writeFileSync(join(outDir, 'questionChoices.mjs'), ts(CHAT, 'questionChoices.ts'))

const T = await import(join(outDir, 'setupThread.mjs'))
const V = await import(join(outDir, 'setupConversation.mjs'))
const C = await import(join(outDir, 'setupCopy.mjs'))
const Q = await import(join(outDir, 'questionChoices.mjs'))

const ev = (event, extra = {}) => ({ kind: 'event', event, ...extra })
const PERMISSION = { id: 'ask-1', kind: 'permission', question: 'Let setup run `curl -s x -o /tmp/y`?', options: ['yes', 'no'], recommended: 'yes', name: 'curl -s x -o /tmp/y', why: 'this touches something outside -- the folder' }
const QUESTION = { id: 'ask-2', kind: 'question', question: 'Which port?', options: ['3000', '5173'], recommended: '5173' }

// ── HIGH-R1: nothing chosen is never "no" ──────────────────────────────────────────────

test('Send answers waits until every question has an answer', () => {
  const qs = [{ id: 'a', options: [] }, { id: 'b', options: [] }, { id: 'c', kind: 'secret', options: [] }]
  assert.equal(Q.readyToSend(qs, {}), false, 'nothing chosen')
  assert.equal(Q.readyToSend(qs, { a: { kind: 'option', id: 'yes' } }), false, 'one of three')
  assert.equal(Q.readyToSend(qs, { a: { kind: 'option', id: 'yes' }, b: { kind: 'other', text: '  ' }, c: { kind: 'secret', value: 'x' } }), false, 'an empty typed answer is no answer')
  assert.equal(Q.readyToSend(qs, { a: { kind: 'option', id: 'yes' }, b: { kind: 'skip' }, c: { kind: 'secret', value: 'x' } }), true, 'an explicit skip is a choice')
})

test('an explicit skip is told apart from nothing chosen', () => {
  const qs = [{ id: 'a', options: [] }, { id: 'b', options: [] }]
  assert.deepEqual(Q.compose(qs, { a: { kind: 'skip' } }), [{ id: 'a', skipped: true }, { id: 'b' }])
})

test('a permission with nothing chosen sends nothing — it is never a refusal', () => {
  const t = T.applyFrame({ ...T.emptyThread(), phase: 'running' }, ev('needs_you', { ask: PERMISSION }))
  const qs = V.pendingQuestions(t, null, true)
  assert.deepEqual(V.answerPlan(t, qs, [{ id: 'ask-1' }]).answers, [], 'nothing chosen: nothing sent')
  assert.deepEqual(V.answerPlan(t, qs, [{ id: 'ask-1', option: 'no' }]).answers, [{ id: 'ask-1', value: 'no' }])
  assert.deepEqual(V.answerPlan(t, qs, [{ id: 'ask-1', option: 'yes' }]).answers, [{ id: 'ask-1', value: 'yes' }])
})

test('a question with nothing chosen sends nothing; a skip is never consent to the recommendation', () => {
  // Run 3: Skip on "Can I run `brew install tree`?" sent "go with what you recommend" = yes.
  const t = T.applyFrame({ ...T.emptyThread(), phase: 'running' }, ev('needs_you', { ask: QUESTION }))
  const qs = V.pendingQuestions(t, null, true)
  assert.deepEqual(V.answerPlan(t, qs, [{ id: 'ask-2' }]).answers, [])
  const skipped = V.answerPlan(t, qs, [{ id: 'ask-2', skipped: true }]).answers[0].value
  assert.match(skipped, /^Skipped/)
  assert.match(skipped, /don’t do it/i)
  assert.match(skipped, /safe/)
  assert.doesNotMatch(skipped, /recommend|go with|preference/i)
})

test('a skipped permission is a no', () => {
  const t = T.applyFrame({ ...T.emptyThread(), phase: 'running' }, ev('needs_you', { ask: PERMISSION }))
  const qs = V.pendingQuestions(t, null, true)
  assert.deepEqual(V.answerPlan(t, qs, [{ id: 'ask-1', skipped: true }]).answers, [{ id: 'ask-1', value: 'no' }])
})

test('a new question arriving keeps the ones already open in place', () => {
  let t = T.applyFrame({ ...T.emptyThread(), phase: 'running' }, ev('needs_you', { ask: PERMISSION }))
  const before = V.pendingQuestions(t, null, true).map(q => q.id)
  t = T.applyFrame(t, ev('needs_you', { ask: QUESTION }))
  assert.deepEqual(V.pendingQuestions(t, null, true).map(q => q.id), [...before, 'ask-2'], 'appended, never reordered')
})

test('the page scrolls to a question only when the first one opens, not under the cursor later', () => {
  assert.equal(V.questionsOpened(0, 1), true)
  assert.equal(V.questionsOpened(1, 2), false)
  assert.equal(V.questionsOpened(2, 2), false)
})

// ── MEDIUM-R5: no dead re-asks ─────────────────────────────────────────────────────────

test('a result mid-conversation never re-asks what the person already refused', () => {
  let t = T.applyFrame({ ...T.emptyThread(), phase: 'running' }, ev('needs_you', { ask: PERMISSION }))
  t = T.applyFrame(t, ev('answered', { id: 'ask-1', value: 'no' }))
  const refused = [{ kind: 'permission', name: 'curl -s x -o /tmp/y', why: 'outside' }]
  t = T.applyFrame(t, ev('done', { frame: { kind: 'done', verified: false, asks: refused } }))
  assert.deepEqual(V.pendingQuestions(t, null, true), [], 'no "Go ahead and try" card')
})

// ── MEDIUM-R3: a verified result survives a Stop or a quit ─────────────────────────────

const VERDICT = {
  kind: 'verdict', verified: true, partial: false, blocked_by: '', why_not_recorded: '', app_url: 'http://localhost:4181',
  runbook: '# How to run\n\n1. npm ci', end_check: [{ kind: 'http_ok', url: 'http://localhost:4181/' }],
  invented: [], commands: [{ argv: ['npm', 'ci'] }],
}

test('a reloaded thread brings back the verified runbook, and Save is offered', () => {
  const t = V.threadFromStatus({ supported: true, recipe: null, running: false, state: 'stopped', pending_asks: [],
    transcript: [{ kind: 'you', text: 'go' }, { kind: 'said', text: 'built it' }, VERDICT, { kind: 'state', state: 'stopped' }] })
  assert.equal(t.runbook, VERDICT.runbook)
  assert.deepEqual(t.endCheck, VERDICT.end_check)
  assert.deepEqual(t.commands, VERDICT.commands)
  assert.equal(t.verified, true)
  assert.equal(V.saveRefusal(t), '', 'Save is offered')
})

test('a run the app was closed under says so, not "You stopped setup"', () => {
  const why = 'The app was closed during setup.'
  const t = V.threadFromStatus({ supported: true, recipe: null, running: false, state: 'stopped', pending_asks: [],
    transcript: [{ kind: 'said', text: 'building' }, { kind: 'state', state: 'stopped', why }] })
  assert.equal(t.stopped, true)
  assert.equal(C.stoppedLine(t), why)
})

test('a verdict from a run that is over does not claim the app is running now', () => {
  const v = { verified: true, partial: false, blockedBy: '' }
  assert.equal(V.verdictLine(v, true), 'Verified. It’s running')
  assert.doesNotMatch(V.verdictLine(v, true, false), /It’s running/)
})

// ── LOW-R7: cards render code and dashes ───────────────────────────────────────────────

test('card text: backticks are code, a spaced "--" is a dash, a flag stays a flag', () => {
  assert.deepEqual(Q.cardSpans('Let setup run `curl --port 3 -o /tmp/y`?'),
    [{ code: false, text: 'Let setup run ' }, { code: true, text: 'curl --port 3 -o /tmp/y' }, { code: false, text: '?' }])
  assert.deepEqual(Q.cardSpans('outside -- the folder'), [{ code: false, text: 'outside — the folder' }])
})

// ── Run 3: raw "--" left in prose ───────────────────────────────────────────────────────

test('a spaced "--" in prose is a dash everywhere setup words are drawn, never inside code', () => {
  assert.equal(Q.dashes('nothing asks the app for anything -- it may be right'), 'nothing asks the app for anything — it may be right')
  assert.equal(Q.dashes('run `npm run dev -- --port 3000` -- then curl it'), 'run `npm run dev -- --port 3000` — then curl it')
  const md = 'Steps -- in order:\n\n```bash\nnpm run dev -- --port 3000\n```\n\nThen -- check it.'
  assert.equal(Q.dashes(md), 'Steps — in order:\n\n```bash\nnpm run dev -- --port 3000\n```\n\nThen — check it.')
  assert.equal(Q.dashes('--port is a flag'), '--port is a flag')
})

// ── Run 3: labels that said something that did not happen ─────────────────────────────

test('a command that exited non-zero FAILED; it did not "not finish"', () => {
  let t = T.applyFrame({ ...T.emptyThread(), phase: 'running' }, ev('step_started', { id: 'curl http://localhost:3000/' }))
  t = T.applyFrame(t, ev('step_finished', { id: 'curl http://localhost:3000/', state: 'failed', exit_code: 7 }))
  const row = C.runTraceSteps(t, null)[0]
  assert.equal(row.state, 'failed')
  assert.equal(row.stateSuffix, '— failed (exit 7)')
})

test('Varic\'s own retry after a failed check says so, not "adjusted the plan"', () => {
  let t = T.applyFrame({ ...T.emptyThread(), phase: 'running' }, ev('fix_applied', { action: 'correct_end_check', attempt: 1 }))
  assert.equal(C.runTraceSteps(t, null)[0].label, 'The check didn’t pass, so setup tried again (attempt 1)')
  t = T.applyFrame({ ...T.emptyThread(), phase: 'running' }, ev('fix_applied', { action: 'replace_step', attempt: 1 }))
  assert.equal(C.runTraceSteps(t, null)[0].label, 'Adjusted the plan and tried again (attempt 1)')
})

// ── Final e2e round: the stop line names who stopped it; option labels render code ────────

test('a project that never ran, and a stop Varic made, are never "You stopped setup"', () => {
  const branchOnly = T.stopThread({ ...T.emptyThread(), asks: [{ id: 'branch-2', kind: 'question', question: 'q' }],
    folds: [{ key: 'branch-1', question: 'q', answer: 'Skipped', skipped: true }] })
  assert.equal(C.stoppedLine(branchOnly), C.NOT_STARTED)
  const ruby = T.stopThread({ ...T.emptyThread(), steps: [{ id: 'Installing Ruby 3.1.4', state: 'failed' }],
    blockedBy: 'Ruby 3.1.4 built without `socket`.', stopReport: { kind: 'blocked', why: 'x', failed: 'x', tried: [], you_do: 'Install Ruby' } })
  assert.equal(C.stoppedLine(ruby), '')
  assert.match(C.stoppedLine(T.stopThread({ ...T.emptyThread(), steps: [{ id: 'npm ci', state: 'ok' }] })), /^You stopped setup\./)
})

test('an option label renders its backticks as code, the way its question does', () => {
  assert.deepEqual(Q.cardSpans('Yes, set up `old`'), [{ code: false, text: 'Yes, set up ' }, { code: true, text: 'old' }])
  const block = readFileSync(join(CHAT, 'QuestionsBlock.tsx'), 'utf8')
  assert.match(block, /<CardText text=\{option\.label\} \/>/)
})
