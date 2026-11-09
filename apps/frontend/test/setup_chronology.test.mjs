// Setup's conversation, round 3 (2026-09-28, owner live on a cloud project):
//
//   · everything the agent does — steps, failures, retries — sits in the trace in the order it
//     happened, live and after a reload; a failure is a card outside it only once the run ENDED on it
//   · "Waiting for your answer" only while a question is actually open
//   · Save is offered only when both planes would accept it; otherwise the reason stands in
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
const outDir = mkdtempSync(join(tmpdir(), 'setup-chronology-'))
const TAB = join(here, '../src/pages/DevToolsPage/HowToRunTab')
const ts = f => transformSync(readFileSync(join(TAB, f), 'utf8'), { loader: 'ts', format: 'esm' }).code
const LEAVES = ['setupThread', 'setupAsks', 'setupCopy', 'unwatchedCopy', 'setupConversation']
for (const m of LEAVES) {
  writeFileSync(join(outDir, `${m}.mjs`), ts(`${m}.ts`)
    .replace(new RegExp(`(['"])\\./(${LEAVES.join('|')})\\1`, 'g'), "'./$2.mjs'"))
}
const T = await import(join(outDir, 'setupThread.mjs'))
const V = await import(join(outDir, 'setupConversation.mjs'))
const C = await import(join(outDir, 'setupCopy.mjs'))

const ev = (event, extra = {}) => ({ kind: 'event', event, ...extra })
const fold = (frames, t = { ...T.emptyThread(), phase: 'running' }) => frames.reduce(T.applyFrame, t)
/** The page as read top to bottom: talk lines and trace rows, in the order drawn. */
function page(t) {
  const rows = C.runTraceSteps(t, null)
  return V.threadSegments(t.messages, rows.length).flatMap(s => s.kind === 'talk'
    ? s.messages.map(m => `${m.kind}:${m.text}`)
    : rows.slice(s.from, s.to).map(r => `row:${r.label}:${r.state}`))
}

const PARTIAL = { kind: 'done', verified: false, partial: true, runbook: '# Run', app_url: 'http://localhost:3000',
  end_check: [{ kind: 'http_ok', url: 'http://localhost:3000/' }], commands: [{ argv: ['pnpm', 'dev'] }],
  // Rebuilt from the command log: no read, no retry, one row per command — NOT the order drawn.
  report: { verified: false, end_passed: true, end_details: [], steps: [{ id: 'pnpm dev', state: 'ok' }] } }

const LIVE = [
  ev('you_said', { text: 'set it up' }),
  ev('step_started', { id: 'pnpm --version' }),
  ev('step_finished', { id: 'pnpm --version', state: 'failed', why: 'exit 127' }),
  ev('said', { text: 'pnpm is missing, using corepack' }),
  ev('fix_applied', { action: 'correct_end_check', attempt: 1 }),
  ev('step_started', { id: 'pnpm --version' }),
  ev('step_finished', { id: 'pnpm --version', state: 'ok' }),
  ev('done', { frame: PARTIAL }),
]
const DRAWN = [
  'you:set it up',
  'row:pnpm --version:failed',
  'said:pnpm is missing, using corepack',
  'row:The check didn’t pass, so setup tried again (attempt 1):done',
  'row:pnpm --version:done',
  'verdict:',
]

test('the trace is the order things happened: a re-run is a new row, a retry sits where it happened', () => {
  const t = fold(LIVE)
  assert.deepEqual(page(t), DRAWN)
  assert.equal(t.endCheck.length, 1, 'the verdict still carries its plan')
})

test('a reload draws the same page from the transcript', () => {
  const t = V.threadFromStatus({ supported: true, recipe: null, running: true, state: 'done', transcript: [
    { kind: 'you', text: 'set it up' },
    { kind: 'step', id: 'pnpm --version', state: 'failed' },
    { kind: 'said', text: 'pnpm is missing, using corepack' },
    { kind: 'retry', attempt: 1, action: 'correct_end_check' },
    { kind: 'step', id: 'pnpm --version', state: 'ok' },
    { kind: 'verdict', verified: false, partial: true, blocked_by: '', why_not_recorded: '', app_url: '' },
    { kind: 'state', state: 'done' },
  ] })
  assert.deepEqual(page(t), DRAWN)
})

test('a failed step is a card outside the trace only once the run has ended on it', () => {
  const working = fold(LIVE.slice(0, 3))
  assert.equal(V.attemptFailedStep(working, false), null, 'still working: a row, not a card')
  assert.equal(V.attemptFailedStep({ ...working, phase: 'done' }, false), null, 'a turn over is not a run ended')
  const ended = T.applyFrame(working, { kind: 'done', verified: false, report: { verified: false, end_passed: false, end_details: [], steps: [] } })
  assert.equal(ended.phase, 'failed')
  assert.equal(V.attemptFailedStep(ended, false)?.id, 'pnpm --version')
  assert.equal(V.attemptFailedStep({ ...ended, runbook: '# r' }, false), null, 'the runbook card carries the verdict')
  const recovered = fold(LIVE.slice(0, 7).concat([{ kind: 'done', verified: false }]))
  assert.equal(V.attemptFailedStep(recovered, false), null, 'it failed, then worked: not what it ended on')
})

test('"Waiting for your answer" only while a question is open', () => {
  const nothingAsked = fold([ev('you_said', { text: 'go' }), ev('waiting', { pending: [], frame: PARTIAL })])
  assert.equal(nothingAsked.phase, 'done')
  assert.equal(V.statusBadge(nothingAsked, true)?.label, 'Done')
  const reloaded = V.threadFromStatus({ supported: true, recipe: null, running: true, state: 'waiting_for_you',
    transcript: [{ kind: 'you', text: 'go' }, { kind: 'state', state: 'waiting_for_you' }], pending_asks: [] })
  assert.equal(reloaded.phase, 'done')
  const ask = { id: 'ask-1', kind: 'choice', question: 'Fake the database?' }
  const asked = fold([ev('needs_you', { ask }), ev('waiting', { pending: [ask] })])
  assert.equal(V.statusBadge(asked, true)?.label, 'Waiting for your answer')
})

test('Save is offered only when it can be saved; otherwise the reason stands in', () => {
  const t = fold(LIVE)
  assert.equal(V.saveRefusal(t), '')
  assert.match(V.saveRefusal({ ...t, endCheck: [] }), /nothing checks that it works/)
  assert.match(V.saveRefusal({ ...t, partial: false, verified: false }), /never worked/)
})

test('a result that never worked says Varic’s reason; the generic line is only the fallback', () => {
  const why = 'the app did not pass Varic’s check: http://localhost:8888/ did not answer'
  const t = V.threadFromStatus({ supported: true, recipe: null, running: true, state: 'done', transcript: [
    { kind: 'you', text: 'set it up' },
    { kind: 'verdict', verified: false, partial: false, blocked_by: '', why_not_recorded: why, app_url: '',
      runbook: '# r', end_check: [{ kind: 'http_ok', url: 'http://localhost:8888/' }] },
    { kind: 'state', state: 'done' },
  ] })
  assert.equal(V.saveRefusal(t), `Not saved: ${why}`)
  assert.equal(V.saveRefusal({ ...t, whyNotRecorded: '' }), 'Not saved: it never worked here')
  assert.equal(V.saveRefusal({ ...t, blockedBy: 'needs your VPN', whyNotRecorded: 'needs your VPN' }),
    'Not saved: setup is blocked', 'the card says the wall once, under Blocked')
  const old = 'the agent\'s answer was refused: you stopped `web` before Varic\'s end check ran'
  assert.equal(V.saveRefusal({ ...t, whyNotRecorded: old }), 'Not saved: it never worked here',
    'a row stored before the reason was written for the person never reads as blaming them')
  assert.equal(V.saveRefusal({ ...t, whyNotRecorded: 'The agent’s answer was refused.' }), 'Not saved: it never worked here')
  assert.equal(V.saveRefusal({ ...t, whyNotRecorded: undefined }), 'Not saved: it never worked here', 'a row with no reason')
})
