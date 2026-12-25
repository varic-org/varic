// Stop on an agent run answers at once: Stopping…, disabled, said to a screen reader, and kept
// while the server says the run is stopping, until the run ends.
// Run: node --test apps/frontend/test/agents_stop_feedback.test.mjs
import { test } from 'node:test'
import { readFileSync } from 'node:fs'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, load, mount, text } from '../test-support/hook_runtime.mjs'

globalThis.window ??= globalThis
const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/AgentsLocalTab/', import.meta.url))
const parts = () => load(`${DIR}threadParts.tsx`)
const button = tree => all(tree, 'Button')[0]
const said = tree => text(all(tree, 'Text').find(t => t.props.role === 'status'))

test('Stop says Stopping… the moment it is clicked, before the request returns', async () => {
  const { StopButton } = await parts()
  let done
  const h = mount(StopButton, { onStop: () => new Promise(r => { done = r }) })
  assert.equal(button(h.tree).props.loading, false)
  assert.equal(said(h.tree), '')
  button(h.tree).props.onClick()
  h.flush()
  assert.equal(button(h.tree).props.loading, true)
  assert.equal(button(h.tree).props.disabled, true, 'a second click sends nothing')
  assert.equal(button(h.tree).props.loadingText, 'Stopping…')
  assert.equal(said(h.tree), 'Stopping')
  done()
  await h.settle()
  // The parent catches a failed stop and shows why; with no `stopping` from the server, Stop is back.
  assert.equal(button(h.tree).props.loading, false)
  assert.equal(button(h.tree).props.disabled, false)
})

test('a run the server says is stopping shows Stopping… in every view, after a reload too', async () => {
  const { StopButton } = await parts()
  const h = mount(StopButton, { stopping: true, onStop() {} })
  assert.equal(button(h.tree).props.loading, true)
  assert.equal(said(h.tree), 'Stopping')
})

const turn = (more = {}) => ({ id: 7, session: 1, status: 'running', source: 'ui', origin: '', error: '', prompt: 'go', final_text: '',
  usage: {}, settings: {}, started_at: null, ended_at: null, ...more })
const agent = { id: 3, name: 'Fixer', provider: 'anthropic', model: 'm', tools: ['read'] }
const steps = { useTurnSteps: () => ({ turn: null, steps: [], live: '', error: '', hiddenBy: [] }) }
const polling = async () => await load(`${DIR}turnPolling.ts`)
const stop = tree => all(tree, 'StopButton')[0]

test('the run detail, the Now card and the chat pass the server’s stopping to Stop', async () => {
  const { RunDetail } = await load(`${DIR}Activity/RunDetail.tsx`, {
    '../runRows': { NEEDS_APPROVAL: 'Needs approval' },
    '../useTurnSteps': steps, '../turnPolling': await polling(), '../threadParts': await parts(),
    '../turnPresentation': { elapsed: () => '', pairSteps: () => [] }, '../triggerPresentation': { stamp: () => '' },
    '../UsageView/format': { compact: String, cost: String }, '../../../../components/ModelPicker/gateway': { modelIdLabel: m => m },
  })
  const row = { id: 7, status: 'running', by: 'you', outcome: 'go' }
  const detail = t => stop(mount(RunDetail, { agent, turn: t, row, onBack() {}, onChat() {}, onSettled() {}, onCancel() {}, onRetry() {}, onRetryWith() {} }).tree)
  assert.equal(detail(turn({ stopping: true })).props.stopping, true)
  assert.equal(detail(turn()).props.stopping, false)
  const asks = { ...row, outcome: 'Needs approval' }
  const chip = tree => all(tree, 'StatusChip')[0]
  assert.equal(chip(mount(RunDetail, { agent, turn: turn(), row: asks, onBack() {}, onChat() {}, onSettled() {}, onCancel() {}, onRetry() {}, onRetryWith() {} }).tree).props.tone, 'waiting')

  const { NowCard } = await load(`${DIR}Activity/NowCard.tsx`, {
    '../runRows': { NEEDS_APPROVAL: 'Needs approval' },
    '../useTurnSteps': steps, '../turnPresentation': { elapsed: () => '', pairSteps: () => [] }, '../homeRows': { nowLine: () => '' },
    '../threadParts': await parts(),
  })
  const now = outcome => chip(mount(NowCard, { run: { ...row, outcome }, onOpen() {}, onStop() {}, onSettled() {} }).tree).props.tone
  assert.deepEqual([now('go'), now('Needs approval')], ['working', 'waiting'])
  const stopped = []
  const card = stop(mount(NowCard, { run: { ...row, stopping: true }, onOpen() {}, onStop: () => stopped.push(7), onSettled() {} }).tree)
  assert.equal(card.props.stopping, true)
  card.props.onStop()
  assert.deepEqual(stopped, [7])

  const { TurnBlock } = await load(`${DIR}ChatThread.tsx`, {
    './useTurnSteps': steps, '../../../services/agentsLocalService': { onBox: () => false },
    '../../../components/ModelPicker/gateway': { modelIdLabel: m => m },
  })
  // a chat's Stop is beside Send, in the composer: the turn itself draws none
  const block = t => stop(mount(TurnBlock, { agent, turn: t, onRetryWith() {}, onSettled() {}, onCancel() {}, onRetry() {}, onTrigger() {} }).tree)
  assert.equal(block(turn({ stopping: true })), undefined)
  const src = f => readFileSync(`${DIR}${f}`, 'utf8')
  assert.match(src('ChatView.tsx'), /<TurnComposer[^>]*stopping=\{!!running\?\.stopping\}/s)
  assert.match(src('TurnComposer.tsx'), /working && onStop && [^\n]*<StopButton composer stopping=\{stopping\} onStop=\{onStop\}/)
})
