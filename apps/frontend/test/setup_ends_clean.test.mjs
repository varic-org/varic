// Setup ends clean and honest (R439 §6): once it finished or stopped nothing is left "Waiting
// for your answer", a withdrawn card is not an answer, and a run Auto let through says so.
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
const outDir = mkdtempSync(join(tmpdir(), 'setup-ends-clean-test-'))
const SRC = join(here, '../src/pages/DevToolsPage/HowToRunTab')

const LEAVES = ['setupThread', 'setupAsks', 'setupCopy', 'unwatchedCopy', 'setupConversation']
for (const m of LEAVES) {
  const js = transformSync(readFileSync(join(SRC, `${m}.ts`), 'utf8'), { loader: 'ts', format: 'esm' }).code
  writeFileSync(join(outDir, `${m}.mjs`), js.replace(new RegExp(`(['"])\\./(${LEAVES.join('|')})\\1`, 'g'), "'./$2.mjs'"))
}
const T = await import(join(outDir, 'setupThread.mjs'))
const V = await import(join(outDir, 'setupConversation.mjs'))

const ASK = { id: 'ask-a-1', kind: 'permission', name: 'docker compose up', key: 'containers', question: 'Start containers with docker compose on this Mac?' }
const asked = () => T.applyFrame(T.emptyThread(), { kind: 'event', event: 'needs_you', ask: ASK })

test('a withdrawn card leaves the open list without folding back as an answer', () => {
  const s = T.applyFrame(asked(), { kind: 'event', event: 'ask_closed', id: ASK.id, why: 'finished' })
  assert.deepEqual(s.asks, [])
  assert.deepEqual(s.folds, [])
  assert.notEqual(s.phase, 'needs-you')
})

test('a finished result over an open card (an older box) is done, with nothing waiting', () => {
  const s = T.applyFrame(asked(), {
    kind: 'event', event: 'waiting', pending: [ASK], frame: { kind: 'done', verified: true, asks: [] },
  })
  assert.equal(s.phase, 'done')
  assert.deepEqual(s.asks, [])
  assert.equal(V.statusBadge(s, true)?.label, 'Done')
})

test('an unfinished result still waits on the card it left open', () => {
  const s = T.applyFrame(asked(), {
    kind: 'event', event: 'waiting', pending: [ASK], frame: { kind: 'done', verified: false, asks: [] },
  })
  assert.equal(s.phase, 'needs-you')
  assert.equal(s.asks.length, 1)
})

test('a command Auto ran without asking is kept where it ran', () => {
  let s = T.applyFrame(T.emptyThread(), { kind: 'event', event: 'step_finished', id: 'npm ci', state: 'ok' })
  s = T.applyFrame(s, { kind: 'event', event: 'auto_allowed', name: 'docker compose up -d', key: 'containers' })
  assert.deepEqual(s.autoAllowed, [{ name: 'docker compose up -d', key: 'containers', at: 1 }])
})

test('a failed step says its cause in words, and a stop carries Varic’s report', () => {
  const diagnosis = { cls: 'disk_full', message: 'Out of disk space: Docker’s disk is full -- 58.0 GB used, 46.0 GB of it reclaimable.' }
  let s = T.applyFrame(T.emptyThread(), { kind: 'event', event: 'step_started', id: 'docker compose up' })
  s = T.applyFrame(s, { kind: 'event', event: 'step_finished', id: 'docker compose up', state: 'failed', exit_code: 1, diagnosis })
  assert.equal(s.steps[0].reason, 'Out of disk space: Docker’s disk is full — 58.0 GB used, 46.0 GB of it reclaimable.')
  const report = { why: 'Setup stopped: one step failed 3 times the same way.', failed: 'x', tried: ['a', 'b', 'c'], you_do: 'Free space.' }
  s = T.applyFrame(s, { kind: 'event', event: 'done', frame: { kind: 'done', verified: false, blocked_by: report.why, stop_report: report } })
  assert.deepEqual(s.stopReport, report)
  assert.equal(s.phase, 'done')
})

test('a message sent after a stop takes the stop box down, live and after a reload', () => {
  const report = { why: 'Setup stopped at this message’s 20-minute budget.', failed: 'x', tried: ['a'], you_do: 'Fix it.' }
  let s = T.applyFrame(T.emptyThread(), { kind: 'event', event: 'done', frame: { kind: 'done', verified: false, stop_report: report } })
  assert.deepEqual(s.stopReport, report)
  s = T.applyFrame(s, { kind: 'event', event: 'you_said', text: 'try again' })
  assert.equal(s.stopReport, null)

  const verdict = { kind: 'verdict', verified: false, partial: false, blocked_by: '', why_not_recorded: '', app_url: '', stop_report: report }
  const status = transcript => V.threadFromStatus({ supported: true, recipe: null, running: true, state: 'running', pending_asks: [], transcript })
  assert.deepEqual(status([{ kind: 'you', text: 'go' }, verdict]).stopReport, report)
  assert.equal(status([{ kind: 'you', text: 'go' }, verdict, { kind: 'you', text: 'try again' }]).stopReport, null)
})

test('a reload does not reopen a card the transcript says was withdrawn', () => {
  const t = V.threadFromStatus({
    supported: true, recipe: null, running: true, state: 'done', pending_asks: [],
    transcript: [
      { kind: 'you', text: 'go' },
      { kind: 'ask', ask: ASK },
      { kind: 'ask_closed', id: ASK.id, why: 'finished' },
      { kind: 'verdict', verified: true, partial: false, blocked_by: '', why_not_recorded: '', app_url: '' },
      { kind: 'state', state: 'done' },
    ],
  })
  assert.deepEqual(t.asks, [])
  assert.equal(t.phase, 'done')
  assert.deepEqual(t.folds, [])
})
