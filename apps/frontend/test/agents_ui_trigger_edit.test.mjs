// Run: node --test apps/frontend/test/agents_ui_trigger_edit.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, load, mount, text, walk } from '../test-support/hook_runtime.mjs'
import { mountCard, renderFields } from '../test-support/trigger_card.mjs'

globalThis.window ??= globalThis
const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/AgentsLocalTab/', import.meta.url))
const agents = [{ id: 1, name: 'Alpha', project_id: 2 }, { id: 2, name: 'Beta', project_id: 2 }]
const trigger = (id, agent_id, more = {}) => ({ id, agent_id, agent_name: agents[agent_id - 1].name, kind: 'schedule', enabled: true,
  config: { days: ['mon'], time: '09:00', prompt: 'check' }, next_fire_at: null, last_fired_at: null, created_at: '', ...more })
const fire = (turn_id, agent_id) => ({ turn_id, trigger_id: 1, agent_id, agent_name: agents[agent_id - 1].name, kind: 'schedule',
  origin: '', status: 'done', started_at: new Date().toISOString(), ended_at: null })
const viewProps = { agents, initialId: null, contextAgent: null, onBack() {}, onChanged() {}, onRun() {}, onConnections() {} }

const loadWith = (file, service) => load(`${DIR}${file}`, {
  '../../../services/agentsTriggerService': { agentsTriggerService: service },
  '../../../utils/apiError': { extractError: (_e, fallback) => fallback },
  '../../../services/agentsLocalService': { onBox: () => false },
})
const button = (tree, name) => all(tree, 'Button').find(b => new RegExp(`^${name}$`).test(text(b)))

function formService() {
  const calls = { created: [], updated: [], removed: [] }
  return { calls, service: {
    create: async body => { calls.created.push(body); return { id: 41, ...body, url: 'https://x/hook' } },
    update: async (id, body) => { calls.updated.push([id, body.enabled]); return { id, ...body } },
    remove: async id => { calls.removed.push(id) },
    test: async () => ({ turn_id: 9 }),
  } }
}

test('Save keeps a paused trigger paused; only a paused one offers Save and turn on', async () => {
  const { calls, service } = formService()
  const paused = await mountCard(service, { trigger: trigger(5, 1, { enabled: false }) })
  button(paused.tree, 'Save').props.onClick()
  await paused.settle()
  button(paused.tree, 'Save and turn on').props.onClick()
  await paused.settle()
  assert.deepEqual(calls.updated, [[5, false], [5, true]])
  const on = await mountCard(service, { trigger: trigger(6, 1) })
  assert.equal(button(on.tree, 'Save and turn on'), undefined)
  button(on.tree, 'Save').props.onClick()
  await on.settle()
  assert.deepEqual(calls.updated.at(-1), [6, true])
})

test('an edited trigger pauses and resumes from its card, and says so', async () => {
  const { calls, service } = formService()
  let changed = 0
  const h = await mountCard(service, { trigger: trigger(5, 1), onChanged: () => changed++ })
  const sw = () => all(h.tree, 'Switch')[0]
  assert.equal(sw().props['aria-label'], 'Every Mon at 09:00 for Alpha, trigger 5: check')
  sw().props.onChange(false)
  await h.settle()
  assert.equal(sw().props.checked, false)
  assert.match(text(h.tree), /Paused/)
  assert.ok(button(h.tree, 'Save and turn on'), 'paused now: Save and turn on is offered')
  sw().props.onChange(true)
  await h.settle()
  assert.deepEqual(calls.updated, [[5, false], [5, true]])
  assert.equal(changed, 2)
})

test('Delete trigger asks first in a dialog; Keep it keeps it, Delete deletes it', async () => {
  const { calls, service } = formService()
  const deleted = []
  const h = await mountCard(service, { trigger: trigger(5, 1), onDeleted: id => deleted.push(id) })
  const modal = () => all(h.tree, 'Modal')[0]
  assert.equal(modal().props.open, false)
  button(h.tree, 'Delete trigger').props.onClick()
  h.flush()
  assert.equal(modal().props.open, true)
  assert.match(text(modal()), /Delete this trigger\?/)
  button(modal(), 'Keep it').props.onClick()
  h.flush()
  assert.equal(modal().props.open, false)
  assert.deepEqual(calls.removed, [])
  button(h.tree, 'Delete trigger').props.onClick()
  h.flush()
  button(modal(), 'Delete').props.onClick()
  await h.settle()
  assert.deepEqual(calls.removed, [5])
  assert.deepEqual(deleted, [5])
})

test('an existing webhook makes a new URL and shows it once', async () => {
  const { service } = formService()
  service.newUrl = async () => ({ url: 'https://x/new' })
  const h = await mountCard(service, { trigger: trigger(5, 1, { kind: 'webhook', config: { prompt: '' } }) })
  const hook = () => renderFields(h)
  assert.equal(hook().props.url, '')
  hook().props.onNewUrl()
  await h.settle()
  assert.equal(hook().props.url, 'https://x/new')
})

test('a new webhook makes no trigger until Add; Add makes it on and shows its URL once', async () => {
  const { calls, service } = formService()
  let closed = 0
  const h = await mountCard(service, { kind: 'webhook', onClose: () => closed++ })
  assert.deepEqual(calls.created, [])
  button(h.tree, 'Add').props.onClick()
  await h.settle()
  assert.equal(calls.created.length, 1)
  assert.equal(calls.created[0].enabled, true)
  assert.equal(all(h.tree, 'Input').find(i => i.props['aria-label'] === 'Webhook URL').props.value, 'https://x/hook')
  assert.equal(closed, 0, 'closed before the URL could be copied')
  assert.equal(button(h.tree, 'Cancel'), undefined, 'the webhook is on: nothing to cancel')
  button(h.tree, 'Done').props.onClick()
  assert.equal(closed, 1)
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
  all(h.tree, 'TriggerCard')[0].props.onDeleted(1)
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
  const h = await mountCard(formService().service)
  all(h.tree, 'TriggerFields')[0].props.onOften('cron')
  h.flush()
  all(h.tree, 'TriggerFields')[0].props.set({ cron: '0 9 * * *' })
  h.flush()
  assert.match(text(renderFields(h)), /Next runs: \S.*·.*·/)
  h.unmount()
})

test('chosen days, an interval in hours and Continue the same chat are saved as set', async () => {
  const { service } = formService()
  const made = []
  service.create = async body => { made.push(body); return { id: 1, ...body } }
  const h = await mountCard(service)
  const f = () => all(h.tree, 'TriggerFields')[0]
  f().props.set({ prompt: 'p', continue: true })
  f().props.onOften('days')
  f().props.set({ days: ['tue', 'thu'] })
  h.flush()
  const shown = renderFields(h)
  assert.ok([...walk(shown)].some(n => n.props['aria-label'] === 'Days'), 'chosen days shows the Days blank')
  button(h.tree, 'Add').props.onClick()
  await h.settle()
  assert.deepEqual(made[0].config.days, ['tue', 'thu'])
  assert.equal(made[0].config.continue, true)
  const repeat = await mountCard(service)
  const g = all(repeat.tree, 'TriggerFields')[0]
  g.props.set({ prompt: 'p', every: 120 })
  g.props.onOften('interval')
  repeat.flush()
  assert.match(text(repeat.tree), /Every 2 h/)
})

test('Test it on a router opens the run on the agent the router sends to', async () => {
  const { service } = formService()
  service.slack = async () => ({ connected: true, listening: true, channels: [{ id: 'C1', name: 'bugs' }] })
  const runs = []
  const router = trigger(5, 1, { kind: 'router', config: { channel_id: 'C1', routes: [{ agent_id: 2, name: 'Bugs' }] } })
  const h = await mountCard(service, { trigger: router, onRun: (...a) => runs.push(a) })
  button(h.tree, 'Test it').props.onClick()
  await h.settle()
  assert.deepEqual(runs, [[2, 9]])
  h.unmount()
})

test('an hourly schedule switched to "N minutes or hours" shows 30 minutes, not 0.5 hours', async () => {
  const h = await mountCard(formService().service, { trigger: trigger(5, 1, { config: { every: 60, prompt: 'p' } }) })
  const f = all(h.tree, 'TriggerFields')[0]
  const blanks = mount(f.type, f.props).tree
  const props = { ...blanks.props, config: { ...blanks.props.config } }
  props.set = patch => { props.config = { ...props.config, ...patch } }
  props.onOften = v => { props.often = v }
  const s = mount(blanks.type, props)
  all(s.tree, 'OptionSelect').find(o => o.props['aria-label'] === 'How often').props.onValueChange('interval')
  s.render()
  const field = label => [...walk(s.tree)].find(n => n.props['aria-label'] === label)
  assert.deepEqual([field('Interval').props.value, field('Interval unit').props.value], [30, 'min'])
})

test('Test it sends a sample that is not JSON as its text, before Add and after it alike', async () => {
  const { service } = formService()
  const sent = []
  service.test = async (_id, payload) => { sent.push(payload); return { turn_id: 9 } }
  const h = await mountCard(service, { kind: 'webhook' })
  all(h.tree, 'TriggerFields')[0].props.webhook.onSample('not json')
  h.flush()
  button(h.tree, 'Test it').props.onClick()
  await h.settle()
  button(h.tree, 'Add').props.onClick()
  await h.settle()
  button(h.tree, 'Test it').props.onClick()
  await h.settle()
  assert.deepEqual(sent, ['not json', 'not json'])
  assert.doesNotMatch(text(h.tree), /Could not test/)
})
