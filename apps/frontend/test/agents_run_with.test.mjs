// "Run with…": a webhook trigger whose prompt takes fields can be started by hand from its card,
// with one box per field.
//
// Run: node --test apps/frontend/test/agents_run_with.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, load, mount, text } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'
import { fields, mountCard } from '../test-support/trigger_card.mjs'

globalThis.window ??= globalThis
const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/AgentsLocalTab/', import.meta.url))
const trigger = { id: 9, agent_id: 1, agent_name: 'Fixer', kind: 'webhook', enabled: true, config: { prompt: 'Fix {{pull_request.html_url}} {{note}}' },
  fields: ['pull_request.html_url', 'note'] }
const button = (h, name) => all(h.tree, 'Button').find(b => text(b) === name)

test('only a webhook whose prompt takes fields offers Run with…', async () => {
  const h = await mountCard({}, { trigger })
  assert.equal(all(h.tree, 'RunWith').length, 0)
  button(h, 'Run with…').props.onClick()
  h.flush()
  assert.equal(all(h.tree, 'RunWith')[0].props.trigger.id, 9)
  const plain = await mountCard({}, { trigger: { ...trigger, fields: [] } })
  assert.equal(button(plain, 'Run with…'), undefined)
  const schedule = await mountCard({}, { trigger: { ...trigger, kind: 'schedule', fields: undefined, config: { prompt: 'p', time: '09:00' } } })
  assert.equal(button(schedule, 'Run with…'), undefined)
})

test('the form asks for each field in words and starts the run with what was typed', async () => {
  const sent = [], ran = []
  let closed = 0
  const { RunWith } = await load(`${DIR}Inspector/RunWith.tsx`, {
    '../../../../services/agentsTriggerService': { agentsTriggerService: { runWith: async (id, inputs) => { sent.push([id, inputs]); return { turn_id: 4 } } } },
    '../../../../utils/apiError': { extractError: (_e, f) => f },
    '../triggerPresentation': await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/triggerPresentation.ts'),
  })
  const h = mount(RunWith, { trigger, onClose: () => { closed++ }, onRun: (a, t) => ran.push([a, t]) })
  assert.match(text(h.tree), /Run Fixer with…/)
  assert.match(text(h.tree), /Pull request link/)
  assert.match(text(h.tree), /note/)
  const run = () => all(h.tree, 'Button').find(b => text(b) === 'Run')
  assert.equal(run().props.disabled, true, 'nothing typed yet')
  all(h.tree, 'Input')[0].props.onChange({ target: { value: 'https://github.com/acme/web/pull/7' } })
  h.flush()
  assert.equal(run().props.disabled, false)
  all(h.tree, 'Input')[0].props.onKeyDown({ key: 'Enter' })
  await h.settle()
  assert.deepEqual(sent, [[9, { 'pull_request.html_url': 'https://github.com/acme/web/pull/7' }]])
  assert.deepEqual(ran, [[1, 4]])
  assert.equal(closed, 1)
})

test('Run with… waits for a changed card to be saved, since it fills the saved prompt', async () => {
  const h = await mountCard({}, { trigger })
  assert.equal(button(h, 'Run with…').props.disabled, false)
  assert.doesNotMatch(text(h.tree), /Save your changes to use Run with/)
  fields(h).props.set({ prompt: 'Review {{pull_request.html_url}}' })
  h.flush()
  assert.equal(button(h, 'Run with…').props.disabled, true)
  assert.match(text(h.tree), /Save your changes to use Run with…: it fills the saved prompt\./)
  fields(h).props.set({ prompt: trigger.config.prompt })
  h.flush()
  assert.equal(button(h, 'Run with…').props.disabled, false)
})

test('a name that ends in s owns without a second s', async () => {
  const { owned } = await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/triggerPresentation.ts')
  assert.equal(owned('Release notes'), 'Release notes’')
  assert.equal(owned('Helper'), 'Helper’s')
  const h = await mountCard({}, { trigger: { ...trigger, agent_id: 1 }, agents: [{ id: 1, name: 'Release notes', project_id: 2, approvals: 'ask' }] })
  assert.match(text(h.tree), /Release notes’ own setting: Asks\./)
})
