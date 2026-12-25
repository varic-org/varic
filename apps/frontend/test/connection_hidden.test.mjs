// An answer that used a connection limited to chosen people, read by someone who may not use
// it: the server blanks it and names the connections (`hidden_by`); these are the words every
// surface puts in its place, and the leaves that pick them.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { loadTs } from '../test-support/ts_bundle.mjs'

const C = await loadTs('../src/utils/connectionAccess.ts')
const { outcome } = await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/runRows.ts')
const { emptyState } = await loadTs('../src/pages/DevToolsPage/WorkflowsTab/nodeLogRows.ts')

test('connection names read as a sentence: two by name, the rest counted', () => {
  assert.equal(C.nameList(['Sentry']), 'Sentry')
  assert.equal(C.nameList(['Sentry', 'Linear']), 'Sentry and Linear')
  assert.equal(C.nameList(['Sentry', 'Linear', 'Jira']), 'Sentry, Linear and Jira')
  assert.equal(C.nameList(['Sentry', 'Linear', 'Jira', 'Prod DB', 'CubeAPM']), 'Sentry, Linear and 3 more')
})

test('each place says the same sentence with its own noun, and the verb agrees', () => {
  const one = ['Sentry']
  const two = ['Sentry', 'Linear']
  assert.equal(C.hiddenSentence(one, 'reply'), 'This reply used Sentry, which is limited to chosen people, so it isn\'t shown to you.')
  assert.equal(C.hiddenSentence(two, 'reply'),
    'This reply used Sentry and Linear, which are limited to chosen people, so it isn\'t shown to you.')
  assert.equal(C.hiddenSentence(one, 'waiting'),
    'This reply is waiting on an approval and used Sentry, which is limited to chosen people, so only they can see and answer it.')
  assert.equal(C.hiddenSentence(two, 'answer'),
    'This answer used Sentry and Linear, which are limited to chosen people, so it isn\'t shown to you.')
  assert.equal(C.hiddenSentence(one, 'step'),
    'This step or one before it used Sentry, which is limited to chosen people, so it isn\'t shown to you.')
  assert.equal(C.hiddenSentence(two, 'banner'),
    'Why it failed isn\'t shown to you: a step used Sentry and Linear, which are limited to chosen people.')
})

test('hidden is what the server says, and only that', () => {
  assert.equal(C.isHidden({}), false)
  assert.equal(C.isHidden({ hidden_by: [] }), false)
  assert.equal(C.isHidden({ hidden_by: ['Sentry'] }), true)
  globalThis.window = { varic: { backend: 'django' } }
  try { assert.equal(C.isHidden({ hidden_by: ['Sentry'] }), true) } finally { delete globalThis.window }
})

test('the short forms for one-line slots', () => {
  assert.equal(C.HIDDEN.chatDone(['Sentry', 'Linear']), 'Used Sentry and Linear · not shown to you')
  assert.equal(C.HIDDEN.chatFailed, 'Failed · not shown to you')
  assert.equal(C.HIDDEN.outcome, 'Answer not shown to you')
  assert.equal(C.HIDDEN.stepSuffix, ' · not shown to you')
  assert.equal(C.HIDDEN.reason, 'Reason not shown to you')
  assert.equal(C.HIDDEN.approvalGone, 'You can no longer answer this — it used a connection limited to chosen people.')
})

const turn = (over) => ({ status: 'done', waiting: false, error: null, final_text: '', hidden_by: ['Sentry'], ...over })

test('a hidden run\'s outcome says it is not shown, and never guesses at its answer', () => {
  assert.equal(outcome(turn({})), 'Answer not shown to you')
  assert.equal(outcome(turn({ status: 'failed' })), 'Failed')
  assert.equal(outcome(turn({ status: 'running', waiting: true })), 'Needs approval')
  assert.equal(outcome(turn({ status: 'running' })), 'Working…')
  assert.equal(outcome(turn({ status: 'cancelled' })), 'Stopped')
  assert.equal(outcome(turn({ hidden_by: [], final_text: 'All green' })), 'All green')
})

test('a hidden workflow step\'s log says why it is empty, running or not', () => {
  const nr = (status) => ({ node_type: 'agent', status, metrics: null, outputs: {}, hidden_by: ['Sentry'] })
  const said = 'This step or one before it used Sentry, which is limited to chosen people, so it isn\'t shown to you.'
  assert.equal(emptyState(nr('done'), [], []), said)
  assert.equal(emptyState(nr('running'), [], []), said)
  assert.equal(emptyState(nr('failed'), [], []), said)
  assert.equal(emptyState({ ...nr('done'), hidden_by: [] }, [], []), 'This step calls no model. What it posted is in the run panel.')
})

test('no hidden-answer words are internal ones', () => {
  const n = ['Sentry']
  const said = JSON.stringify([...['reply', 'waiting', 'answer', 'step', 'banner'].map(k => C.hiddenSentence(n, k)),
    C.HIDDEN.chatDone(n), C.HIDDEN.chatFailed, C.HIDDEN.outcome, C.HIDDEN.stepSuffix, C.HIDDEN.reason, C.HIDDEN.approvalGone])
  assert.doesNotMatch(said, /\b(acl|grant|restricted|redacted|permission)/i)
})
