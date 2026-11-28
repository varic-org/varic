// Run: node --test apps/frontend/test/agents_ui_trigger_edit.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, byText, load, mount, text, walk } from '../test-support/hook_runtime.mjs'

globalThis.window ??= globalThis
const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/AgentsLocalTab/', import.meta.url))
const agents = [{ id: 1, name: 'Alpha', project_id: 2 }, { id: 2, name: 'Beta', project_id: 2 }]
const trigger = (id, agent_id, more = {}) => ({ id, agent_id, agent_name: agents[agent_id - 1].name, kind: 'schedule', enabled: true,
  config: { days: ['mon'], time: '09:00', prompt: 'check' }, next_fire_at: null, last_fired_at: null, created_at: '', ...more })
const fire = (turn_id, agent_id) => ({ turn_id, trigger_id: 1, agent_id, agent_name: agents[agent_id - 1].name, kind: 'schedule',
  origin: '', status: 'done', started_at: new Date().toISOString(), ended_at: null })
const noop = { onClose() {}, onSaved() {}, onDeleted() {}, onRun() {}, onConnections() {} }
const viewProps = { agents, projectId: 2, initialId: null, contextAgent: null, onBack() {}, onChanged() {}, onRun() {}, onConnections() {} }

const loadWith = (file, service) => load(`${DIR}${file}`, {
  '../../../services/agentsTriggerService': { agentsTriggerService: service },
  '../../../utils/apiError': { extractError: (_e, fallback) => fallback },
  '../../../services/agentsLocalService': { onBox: () => false },
})
const button = (tree, name) => all(tree, 'Button').find(b => new RegExp(`^${name}$`).test(text(b)))

function formService() {
  const calls = { created: [], updated: [], removed: [] }
  return { calls, service: {
    slack: async () => ({ connected: false }),
    list: async () => [],
    create: async body => { calls.created.push(body); return { id: 41, ...body, url: 'https://x/hook' } },
    update: async (id, body) => { calls.updated.push([id, body.enabled]); return { id, ...body } },
    remove: async id => { calls.removed.push(id) },
    test: async () => ({ turn_id: 9 }),
  } }
}

test('Save keeps a paused trigger paused; only a paused one offers Save and turn on', async () => {
  const { calls, service } = formService()
  const { TriggerForm } = await loadWith('TriggerForm.tsx', service)
  const paused = mount(TriggerForm, { ...noop, agents, projectId: 2, trigger: trigger(5, 1, { enabled: false }) })
  button(paused.tree, 'Save').props.onClick()
  await paused.settle()
  button(paused.tree, 'Save and turn on').props.onClick()
  await paused.settle()
  assert.deepEqual(calls.updated, [[5, false], [5, true]])
  const on = mount(TriggerForm, { ...noop, agents, projectId: 2, trigger: trigger(6, 1) })
  assert.equal(button(on.tree, 'Save and turn on'), undefined)
  button(on.tree, 'Save').props.onClick()
  await on.settle()
  assert.deepEqual(calls.updated.at(-1), [6, true])
})

test('picking Webhook makes no trigger; Turn on makes it and shows its URL once', async () => {
  const { calls, service } = formService()
  let saved = 0
  const { TriggerForm } = await loadWith('TriggerForm.tsx', service)
  const h = mount(TriggerForm, { ...noop, agents, projectId: 2, onSaved: () => saved++ })
  const cards = all(h.tree, 'ChoiceCards')[0]
  cards.props.onChange(cards.props.items.find(i => i.title === 'Webhook').value)
  await h.settle()
  assert.deepEqual(calls.created, [])
  const url = () => [...walk(h.tree)].find(n => 'onSample' in n.props).props.url  // WebhookFields shows it once
  assert.equal(url(), '')
  button(h.tree, 'Turn on').props.onClick()
  await h.settle()
  assert.equal(calls.created.length, 1)
  assert.equal(calls.created[0].enabled, true)
  assert.equal(url(), 'https://x/hook')
  assert.equal(saved, 0, 'closed before the URL could be copied')
  assert.equal(button(h.tree, 'Cancel'), undefined, 'the webhook is on: nothing to cancel')
  button(h.tree, 'Done').props.onClick()
  assert.equal(saved, 1)
  h.unmount()
  assert.deepEqual(calls.removed, [])
})

test('a new webhook says when its URL appears', async () => {
  const { WebhookFields } = await loadWith('WebhookFields.tsx', {})
  const fields = mount(WebhookFields, { prompt: '', onPrompt() {}, sample: '{}', onSample() {}, url: '' })
  assert.match(text(fields.tree), /The URL appears when you turn it on or test it/)
})

test('a deleted trigger leaves the list at once, even when the reload fails', async () => {
  let lists = 0
  const service = { list: async () => { if (lists++) throw new Error('502'); return [trigger(1, 1), trigger(2, 1)] }, fires: async () => [] }
  const { TriggersView } = await loadWith('TriggersView.tsx', service)
  const h = mount(TriggersView, { ...viewProps, initialId: 1 })
  await h.settle()
  h.tree.props.onDeleted(1)
  await h.settle()
  assert.equal(all(h.tree, 'Switch').length, 1)
  h.unmount()
})

test('Recent fires for one agent shows only its fires', async () => {
  const service = { list: async () => [trigger(1, 1)], fires: async () => [fire(8, 1), fire(9, 2)] }
  const { TriggersView } = await loadWith('TriggersView.tsx', service)
  const h = mount(TriggersView, { ...viewProps, contextAgent: agents[0] })
  await h.settle()
  const fires = all(h.tree, 'Button').map(text).filter(t => t.includes('→'))
  assert.deepEqual(fires.map(t => t.match(/→ (Alpha|Beta)/)[1]), ['Alpha'])
  h.unmount()
})

test('a webhook row shows the first line of its own prompt', async () => {
  const long = 'x'.repeat(200)
  const hook = (id, prompt) => trigger(id, 1, { kind: 'webhook', config: { prompt } })
  const service = { list: async () => [hook(1, 'Triage {{issue.title}}\nthen label it'), hook(2, long), hook(3, '')], fires: async () => [] }
  const { TriggersView } = await loadWith('TriggersView.tsx', service)
  const h = mount(TriggersView, viewProps)
  await h.settle()
  const rows = all(h.tree, 'Button').map(text).filter(t => t.startsWith('When its'))
  assert.match(rows[0], /“Triage {{issue.title}}”/)
  assert.doesNotMatch(rows[0], /then label it/)
  assert.ok(rows[1].length < 150 && rows[1].includes('…'), rows[1])
  assert.match(rows[2], /the prompt filled from the body/)
  h.unmount()
})

test('cron next runs follow agents_core: either day field, steps, ranges', async () => {
  const { cronRuns } = await loadWith('triggerPresentation.ts', {})
  const after = new Date(2026, 9, 6, 10, 7)  // a Tuesday
  const at = (expr, n = 3) => cronRuns(expr, n, after).map(d => `${d.getDate()} ${d.getHours()}:${d.getMinutes()}`)
  assert.deepEqual(at('*/15 * * * *'), ['6 10:15', '6 10:30', '6 10:45'])
  assert.deepEqual(at('0 9 * * 1-5'), ['7 9:0', '8 9:0', '9 9:0'])
  assert.deepEqual(at('0 9 1 * 0'), ['11 9:0', '18 9:0', '25 9:0'])  // a Sunday or the 1st
  assert.deepEqual(at('0 9 31 2 *'), [])
  assert.deepEqual(at('61 * * * *'), [])
  assert.deepEqual(at('* *'), [])
})

test('Cron shows its next runs', async () => {
  const { TriggerForm } = await loadWith('TriggerForm.tsx', formService().service)
  const h = mount(TriggerForm, { ...noop, agents, projectId: 2 })
  all(h.tree, 'SegmentedControl').find(s => s.props.items.some(i => i.value === 'cron')).props.onChange('cron')
  h.flush()
  ;[...walk(h.tree)].find(n => n.props['aria-label'] === 'Cron schedule').props.onChange({ target: { value: '0 9 * * *' } })
  h.flush()
  assert.match(text(h.tree), /Next runs: \S.*·.*·/)
  h.unmount()
})

test('Test it on a router opens the run on the agent the router sends to', async () => {
  const { service } = formService()
  service.slack = async () => ({ connected: true, channels: [{ id: 'C1', name: 'bugs' }] })
  const runs = []
  const { TriggerForm } = await loadWith('TriggerForm.tsx', service)
  const router = trigger(5, 1, { kind: 'router', config: { channel_id: 'C1', routes: [{ agent_id: 2, name: 'Bugs' }] } })
  const h = mount(TriggerForm, { ...noop, agents, projectId: 2, trigger: router, onRun: (...a) => runs.push(a) })
  await h.settle()
  button(h.tree, 'Test it').props.onClick()
  await h.settle()
  assert.deepEqual(runs, [[2, 9]])
  h.unmount()
})
