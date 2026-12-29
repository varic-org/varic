// Home's reads stay bounded: a re-render alone reads nothing (no request storm while an agent
// works), and the steps of a running turn are polled once per interval.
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
  '../../../../services/agentsLocalService': { agentsLocalService: service },
}))
const agent = (id, more = {}) => ({ id, name: `A${id}`, project_id: 2, workspace_id: 1, box_id: null, working: 0, last_turn: null, ...more })

test('a working agent: re-renders read nothing; its steps are read once per poll', async t => {
  t.mock.timers.enable({ apis: ['setInterval', 'setTimeout'] })
  const calls = { steps: 0, providers: 0 }
  const { useHomeData, STEPS_POLL } = await hook({
    getSteps: async () => { calls.steps++; return { steps: [], turn_status: 'running' } },
    providers: async () => { calls.providers++; return [] },
  })
  const props = { agents: [agent(1, { working: 1, last_turn: { id: 50, status: 'running' } }), agent(2)] }
  const h = mount(p => useHomeData(p.agents), props)
  await h.settle()
  // The parent re-renders on every poll and on every trigger refresh, with a new array each time.
  for (let i = 0; i < 30; i++) { props.agents = [...props.agents]; h.render() }
  await h.settle()
  assert.deepEqual(calls, { steps: 1, providers: 1 })
  for (let i = 0; i < 3; i++) { t.mock.timers.tick(STEPS_POLL); await h.settle() }
  assert.equal(calls.steps, 4, 'one read per interval')
  props.agents = [agent(1, { last_turn: { id: 50, status: 'done' } }), agent(2)]
  h.render()
  for (let i = 0; i < 3; i++) { t.mock.timers.tick(STEPS_POLL); await h.settle() }
  assert.equal(calls.steps, 4, 'nothing running: no polling')
  h.unmount()
})
