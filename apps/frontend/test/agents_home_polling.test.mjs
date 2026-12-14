// Home's reads stay bounded: a re-render alone reads nothing (no request storm while an agent
// works), the steps of a running turn are polled once per interval, the 7-day usage that lands
// after a re-render is kept, and a failed usage read is tried again.
//
// Run: node --test apps/frontend/test/agents_home_polling.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { load, mount } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

globalThis.window ??= globalThis
const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/AgentsLocalTab/', import.meta.url))
const hook = async service => (await load(`${DIR}Home/useHomeData.ts`, {
  '../agentsCache': await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/agentsCache.ts'),
  '../agentScope': await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/agentScope.ts'),
  '../turnPolling': await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/turnPolling.ts'),
  '../../../../services/agentsLocalService': { agentsLocalService: service },
}))
const agent = (id, more = {}) => ({ id, name: `A${id}`, project_id: 2, workspace_id: 1, box_id: null, working: 0, last_turn: null, ...more })
const usage = { totals: { runs: 1, failed: 0 }, daily: [] }

test('a working agent: re-renders read nothing; its steps are read once per poll', async t => {
  t.mock.timers.enable({ apis: ['setInterval', 'setTimeout'] })
  const calls = { steps: 0, usage: 0, providers: 0 }
  const { useHomeData, STEPS_POLL } = await hook({
    getSteps: async () => { calls.steps++; return { steps: [], turn_status: 'running' } },
    usage: async () => { calls.usage++; return usage },
    providers: async () => { calls.providers++; return [] },
  })
  const props = { agents: [agent(1, { working: 1, last_turn: { id: 50, status: 'running' } }), agent(2)] }
  const h = mount(p => useHomeData(p.agents), props)
  await h.settle()
  // The parent re-renders on every poll and on every trigger refresh, with a new array each time.
  for (let i = 0; i < 30; i++) { props.agents = [...props.agents]; h.render() }
  await h.settle()
  assert.deepEqual(calls, { steps: 1, usage: 2, providers: 1 })
  for (let i = 0; i < 3; i++) { t.mock.timers.tick(STEPS_POLL); await h.settle() }
  assert.equal(calls.steps, 4, 'one read per interval')
  props.agents = [agent(1, { last_turn: { id: 50, status: 'done' } }), agent(2)]
  h.render()
  for (let i = 0; i < 3; i++) { t.mock.timers.tick(STEPS_POLL); await h.settle() }
  assert.equal(calls.steps, 4, 'nothing running: no polling')
  assert.equal(calls.usage, 3, 'its last run finished: its week is read again, once')
  h.unmount()
})

test('usage that lands after a re-render is kept; a failed read is tried again', async t => {
  t.mock.timers.enable({ apis: ['setInterval', 'setTimeout'] })
  let fail = true
  let release
  const gate = new Promise(r => { release = r })
  const { useHomeData, USAGE_RETRY } = await hook({
    usage: async id => { if (id === 8) { if (fail) throw new Error('down'); return usage } await gate; return usage },
    providers: async () => [],
  })
  const props = { agents: [agent(7), agent(8)] }
  const h = mount(p => useHomeData(p.agents), props)
  props.agents = [...props.agents]
  h.render()
  release()
  await h.settle()
  assert.equal(h.tree.usage[7], usage, 'resolved data survives the re-render that came first')
  assert.equal(h.tree.usage[8], undefined)
  fail = false
  t.mock.timers.tick(USAGE_RETRY)
  await h.settle()
  assert.equal(h.tree.usage[8], usage, 'retried')
  h.unmount()
})
