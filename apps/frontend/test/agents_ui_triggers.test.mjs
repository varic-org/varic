// Run: node --test apps/frontend/test/agents_ui_triggers.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, byText, load, mount, text, walk } from '../test-support/hook_runtime.mjs'

globalThis.window ??= globalThis
const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/AgentsLocalTab/', import.meta.url))
const agents = [{ id: 1, name: 'Alpha', project_id: 2 }, { id: 2, name: 'Beta', project_id: 2 }]
const schedule = (id, agent_id, prompt) => ({ id, agent_id, agent_name: agents[agent_id - 1].name, kind: 'schedule', enabled: true,
  config: { days: ['mon'], time: '09:00', prompt }, next_fire_at: null, last_fired_at: null, created_at: '' })

async function loadWith(file, service) {
  return load(`${DIR}${file}`, {
    '../../../services/agentsTriggerService': { agentsTriggerService: service },
    '../../../utils/apiError': { extractError: (_e, fallback) => fallback },
    '../../../services/agentsLocalService': { onBox: () => false },
  })
}

test('Pause all pauses only the visible triggers and shows them paused when the reload fails', async () => {
  let lists = 0
  const paused = []
  const service = {
    list: async () => { if (lists++) throw new Error('502'); return [schedule(1, 1, 'one'), schedule(2, 1, 'two'), schedule(3, 2, 'three')] },
    fires: async () => [],
    update: async id => { paused.push(id); return {} },
  }
  const { TriggersView } = await loadWith('TriggersView.tsx', service)
  const h = mount(TriggersView, { agents, projectId: 2, initialId: null, contextAgent: agents[0],
    onBack() {}, onChanged() {}, onRun() {}, onConnections() {} })
  await h.settle()
  byText(h.tree, 'Button', /Pause all/).props.onClick()
  await h.settle()
  assert.deepEqual(paused.sort(), [1, 2], 'Beta’s trigger is not in this view')
  assert.deepEqual(all(h.tree, 'Switch').map(s => s.props.checked), [false, false])
  h.unmount()
})

test('trigger rows have their own labels, and fires show a date and a deleted trigger', async () => {
  const yesterday = new Date(Date.now() - 86_400_000).toISOString()
  const service = {
    list: async () => [schedule(1, 1, 'one'), schedule(2, 1, 'two')],
    fires: async () => [{ turn_id: 8, trigger_id: 1, agent_id: 1, agent_name: 'Alpha', kind: 'schedule', origin: '', status: 'failed', started_at: yesterday, ended_at: yesterday },
      { turn_id: 9, trigger_id: 7, agent_id: 1, agent_name: 'Alpha', kind: null, origin: '', status: 'done', started_at: yesterday, ended_at: yesterday }],
    update: async () => ({}),
  }
  const { TriggersView } = await loadWith('TriggersView.tsx', service)
  const h = mount(TriggersView, { agents, projectId: 2, initialId: null, contextAgent: null,
    onBack() {}, onChanged() {}, onRun() {}, onConnections() {} })
  await h.settle()
  const labels = all(h.tree, 'Switch').map(s => s.props['aria-label'])
  assert.equal(new Set(labels).size, 2, labels.join(' | '))
  assert.equal(byText(h.tree, 'Box', /^Next: .*Last: .* · failed$/).props.whiteSpace, 'nowrap', '“Last: Oct 4, 10:47 PM · failed” stays on one line')
  const fire = text(byText(h.tree, 'Button', /deleted trigger/))
  assert.match(fire, /deleted trigger → Alpha/)
  const day = new Date(yesterday).toLocaleDateString([], { month: 'short' })
  assert.ok(fire.includes(day), `${fire} has no date`)
  h.unmount()
})

function webhookService() {
  const removed = []
  let release
  return {
    removed,
    finishRemove: () => release(),
    service: {
      slack: async () => ({ connected: false }),
      list: async () => [],
      create: async body => ({ id: 41, ...body, url: 'https://x/hook' }),
      update: async (id, body) => ({ id, ...body }),
      remove: id => { removed.push(id); return new Promise(r => { release = r }) },
      test: async () => ({ turn_id: 77 }),
    },
  }
}
// What starts it is the design system's ChoiceCards: pick by the card's title.
const pick = (tree, name) => { const cards = all(tree, 'ChoiceCards')[0]; cards.props.onChange(cards.props.items.find(i => i.title === name).value) }

test('a tested webhook is deleted when the form goes away unsaved', async () => {
  const w = webhookService()
  const { TriggerForm } = await loadWith('TriggerForm.tsx', w.service)
  const h = mount(TriggerForm, { agents, projectId: 2, onClose() {}, onSaved() {}, onRun() {}, onConnections() {} })
  pick(h.tree, 'Webhook')
  h.flush()
  byText(h.tree, 'Button', /^Test it$/).props.onClick()
  await h.settle()
  h.unmount()
  assert.deepEqual(w.removed, [41])
})

test('Cancel waits for a tested webhook to be deleted before the list reloads', async () => {
  const w = webhookService()
  let closed = 0
  const { TriggerForm } = await loadWith('TriggerForm.tsx', w.service)
  const h = mount(TriggerForm, { agents, projectId: 2, onClose: () => closed++, onSaved() {}, onRun() {}, onConnections() {} })
  pick(h.tree, 'Webhook')
  h.flush()
  byText(h.tree, 'Button', /^Test it$/).props.onClick()
  await h.settle()
  byText(h.tree, 'Button', /^Cancel$/).props.onClick()
  await h.settle()
  assert.equal(closed, 0, 'closed while the draft still exists')
  w.finishRemove()
  await h.settle()
  assert.equal(closed, 1)
  h.unmount()
  assert.deepEqual(w.removed, [41], 'deleted once')
})

test('a saved trigger moves to the agent chosen in the form', async () => {
  const w = webhookService()
  const saved = []
  w.service.update = async (id, body) => { saved.push(body); return { id, ...body } }
  const { TriggerForm } = await loadWith('TriggerForm.tsx', w.service)
  const h = mount(TriggerForm, { agents, projectId: 2, trigger: schedule(5, 1, 'check'), onClose() {}, onSaved() {}, onRun() {}, onConnections() {} })
  const agent = all(h.tree, 'OptionSelect').find(n => n.props['aria-label'] === 'Agent')
  assert.equal(agent.props.items.find(i => i.value === agent.props.value).label, 'Alpha')
  agent.props.onValueChange(agent.props.items.find(i => i.label === 'Beta').value)
  h.flush()
  byText(h.tree, 'Button', /^Save$/).props.onClick()
  await h.settle()
  assert.equal(saved[0].agent_id, 2)
  h.unmount()
})

test('Repeat every with no interval yet previews no day and time', async () => {
  const { TriggerForm } = await loadWith('TriggerForm.tsx', webhookService().service)
  const h = mount(TriggerForm, { agents, projectId: 2, onClose() {}, onSaved() {}, onRun() {}, onConnections() {} })
  all(h.tree, 'SegmentedControl').find(s => s.props.items.some(i => i.value === 'repeat')).props.onChange('repeat')
  h.flush()
  const preview = text(h.tree)
  assert.match(preview, /Every … min/)
  assert.doesNotMatch(preview, /Every day at 09:00/)
  h.unmount()
})

test('two webhooks of one agent with one prompt still have their own switch labels', async () => {
  const hook = id => ({ ...schedule(id, 1, 'same'), kind: 'webhook' })
  const { TriggersView } = await loadWith('TriggersView.tsx', { list: async () => [hook(1), hook(2)], fires: async () => [] })
  const h = mount(TriggersView, { agents, projectId: 2, initialId: null, contextAgent: null,
    onBack() {}, onChanged() {}, onRun() {}, onConnections() {} })
  await h.settle()
  const labels = all(h.tree, 'Switch').map(s => s.props['aria-label'])
  assert.equal(new Set(labels).size, 2, labels.join(' | '))
  h.unmount()
})

test('a fire of a deleted trigger (trigger_id null) marks no trigger failed', async () => {
  const { latestFailures } = await loadWith('triggerPresentation.ts', {})
  assert.equal(latestFailures([{ turn_id: 1, trigger_id: null, status: 'failed', started_at: '2026-10-04T10:00:00Z' }]).size, 0)
})

test('At a time previews days and time, not a repeat or cron set before', async () => {
  const { TriggerForm } = await loadWith('TriggerForm.tsx', webhookService().service)
  const h = mount(TriggerForm, { agents, projectId: 2, onClose() {}, onSaved() {}, onRun() {}, onConnections() {} })
  const when = () => all(h.tree, 'SegmentedControl').find(s => s.props.items.some(i => i.value === 'repeat'))
  when().props.onChange('repeat')
  h.flush()
  ;[...walk(h.tree)].find(n => n.props['aria-label'] === 'How often').props.onChange({ target: { value: '10' } })
  h.flush()
  when().props.onChange('time')
  h.flush()
  assert.doesNotMatch(text(h.tree), /Every 10 min/)
  assert.match(text(h.tree), /Every weekday at 09:00/)
  h.unmount()
})

async function testedWebhook() {
  const w = webhookService()
  const runs = []
  w.service.test = async id => { runs.push(id); return { turn_id: 77 } }
  const { TriggerForm } = await loadWith('TriggerForm.tsx', w.service)
  const h = mount(TriggerForm, { agents, projectId: 2, onClose() {}, onSaved() {}, onRun() {}, onConnections() {} })
  pick(h.tree, 'Webhook')
  await h.settle()
  byText(h.tree, 'Button', /^Test it$/).props.onClick()
  await h.settle()
  assert.deepEqual(runs, [41])
  return { w, h }
}

test('Test it then Cancel deletes the webhook that was never turned on', async () => {
  const { w, h } = await testedWebhook()
  byText(h.tree, 'Button', /^Cancel$/).props.onClick()
  await h.settle()
  assert.deepEqual(w.removed, [41])
  h.unmount()
})

test('Turn on keeps the webhook when the form goes away', async () => {
  const { w, h } = await testedWebhook()
  byText(h.tree, 'Button', /^Turn on$/).props.onClick()
  await h.settle()
  h.unmount()
  assert.deepEqual(w.removed, [])
})

async function newSchedule() {
  const w = webhookService()
  const created = [], updated = [], runs = []
  let next = 50
  w.service.create = async body => { created.push(body); return { id: next++, ...body } }
  w.service.update = async (id, body) => { updated.push([id, body.enabled]); return { id, ...body } }
  w.service.test = async id => { runs.push(id); return { turn_id: 9 } }
  const { TriggerForm } = await loadWith('TriggerForm.tsx', w.service)
  const h = mount(TriggerForm, { agents, projectId: 2, onClose() {}, onSaved() {}, onRun() {}, onConnections() {} })
  ;[...walk(h.tree)].find(n => n.props['aria-label'] === 'Prompt').props.onChange({ target: { value: 'check' } })
  h.flush()
  const test = async () => { byText(h.tree, 'Button', /^Test it$/).props.onClick(); await h.settle() }
  return { w, h, created, updated, runs, test }
}

test('Test it on a new schedule reuses one paused trigger and deletes it on close', async () => {
  const { w, h, created, updated, runs, test } = await newSchedule()
  await test()
  await test()
  assert.equal(created.length, 1, 'the second Test it makes another trigger')
  assert.equal(created[0].enabled, false)
  assert.deepEqual(updated, [[50, false]])
  assert.deepEqual(runs, [50, 50])
  h.unmount()
  assert.deepEqual(w.removed, [50])
})

test('Turn on after Test it keeps that one trigger', async () => {
  const { w, h, created, updated, test } = await newSchedule()
  await test()
  byText(h.tree, 'Button', /^Turn on$/).props.onClick()
  await h.settle()
  h.unmount()
  assert.equal(created.length, 1)
  assert.deepEqual(updated, [[50, true]])
  assert.deepEqual(w.removed, [])
})

test('Cron with no expression yet previews no day and time', async () => {
  const { TriggerForm } = await loadWith('TriggerForm.tsx', webhookService().service)
  const h = mount(TriggerForm, { agents, projectId: 2, onClose() {}, onSaved() {}, onRun() {}, onConnections() {} })
  all(h.tree, 'SegmentedControl').find(s => s.props.items.some(i => i.value === 'cron')).props.onChange('cron')
  h.flush()
  assert.match(text(h.tree), /Cron …/)
  assert.doesNotMatch(text(h.tree), /Every weekday at 09:00/)
  h.unmount()
})
