// One run open in an agent's Activity: Retry opens the new run once, its buttons wait while it is
// asked; a running run can be stopped from its detail; and the open run stays open when newer runs
// push it off the first page.
//
// Run: node --test apps/frontend/test/agents_activity_run.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, load, mount, text } from '../test-support/hook_runtime.mjs'

globalThis.window ??= globalThis
const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/AgentsLocalTab/', import.meta.url))
const agent = { id: 3, name: 'Fixer', project_id: 2, workspace_id: 4, provider: 'anthropic', model: 'm', effort: '', tools: ['read'] }
const turn = (id, status = 'done') => ({ id, session: 1, status, source: 'app', origin: '', error: '', prompt: 'go', final_text: '', usage: {}, settings: { model: 'm' }, started_at: null, ended_at: null })
const errors = { extractError: (_e, fallback) => fallback }

async function activity(turns, service) {
  const { ActivityView } = await load(`${DIR}Activity/index.tsx`, {
    '../../../../services/agentsLocalService': { agentsLocalService: service },
    '../../../../services/agentsTriggerService': { agentsTriggerService: {} },
    '../../../../utils/apiError': errors,
    '../../../../components/SlackConnect/useSlack': { pageHandle: () => 'varic' },
    '../useAgentActivity': { useAgentActivity: () => ({ turns, more: false, usage: null, error: '', reload: async () => {}, loadOlder: async () => [] }) },
    '../runRows': await load(`${DIR}runRows.ts`),
    '../turnPolling': await load(`${DIR}turnPolling.ts`),
  })
  const opened = []
  const props = { agent, triggers: [], blocked: '', runId: 5, onRun: id => { opened.push(id); props.runId = id }, onChat() {}, onTrigger() {}, onRefresh() {} }
  const h = mount(ActivityView, props)
  await h.settle()
  return { h, opened, detail: () => all(h.tree, 'RunDetail')[0] }
}

test('Retry and Retry with this model open the new run, once', async () => {
  const { h, opened, detail } = await activity([turn(5, 'failed')], {
    retryTurn: async () => ({ turn_id: 12, session: 1, queued: false }),
    startTurn: async () => ({ turn_id: 13, session: 1, queued: false }),
    getTurn: async id => turn(id, 'running'),
  })
  await detail().props.onRetry(5)
  await h.settle()
  assert.deepEqual(opened, [12])
  await detail().props.onRetryWith(turn(5, 'failed'), 'other')
  assert.deepEqual(opened, [12, 13])
  await h.settle()
  assert.equal(detail().props.turn.id, 13, 'the new run shows, though the poll has not listed it yet')
})

test('the open run stays open when newer runs push it off the first page', async () => {
  const asked = []
  const { h, detail } = await activity([turn(9), turn(8)], { getTurn: async id => { asked.push(id); return turn(id) } })
  await h.settle()
  assert.deepEqual(asked, [5])
  assert.equal(detail()?.props.turn.id, 5)
})

test('Retry waits while it is asked: no second run from a second click', async () => {
  const { TurnFailure } = await load(`${DIR}TurnFailure.tsx`, { './agentModels': { useAgentModelPicker: () => ({}) } })
  let done
  const h = mount(TurnFailure, { agent, turn: turn(5, 'failed'), steps: [], onRetry: () => new Promise(r => { done = r }), onRetryWith() {} })
  const retry = () => all(h.tree, 'Button').find(b => text(b) === 'Retry')
  retry().props.onClick()
  h.flush()
  assert.equal(retry().props.disabled, true)
  done()
  await h.settle()
  assert.equal(retry().props.disabled, false)
})

test('a running run’s detail has Stop, which stops that run', async () => {
  const { RunDetail } = await load(`${DIR}Activity/RunDetail.tsx`, {
    '../useTurnSteps': { useTurnSteps: () => ({ turn: null, steps: [], live: '', error: '', hiddenBy: [] }) },
    '../turnPresentation': { elapsed: () => '', pairSteps: () => [] },
    '../turnPolling': await load(`${DIR}turnPolling.ts`),
    '../triggerPresentation': { stamp: () => '' },
    '../UsageView/format': { compact: String, cost: String },
    '../../../../components/ModelPicker/gateway': { modelIdLabel: m => m },
    '../threadParts': await load(`${DIR}threadParts.tsx`),
  })
  const stopped = []
  const props = run => ({ agent, turn: run, row: { id: run.id, status: run.status, by: 'you', outcome: 'go', input: null, output: null, cachedPct: null, cost: null },
    onBack() {}, onChat() {}, onSettled() {}, onCancel: id => stopped.push(id), onRetry() {}, onRetryWith() {}, onTrigger() {} })
  const stop = tree => all(tree, 'StopButton')[0]
  stop(mount(RunDetail, props(turn(7, 'running'))).tree).props.onStop()
  assert.deepEqual(stopped, [7])
  assert.equal(stop(mount(RunDetail, props(turn(7, 'done'))).tree), undefined, 'a finished run has none')
})
