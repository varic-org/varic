// Run: node --test apps/frontend/test/agents_ui_state.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { load, mount } from '../test-support/hook_runtime.mjs'

const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/AgentsLocalTab/', import.meta.url))
const SERVICE = '../../../services/agentsLocalService'
const service = { agentsLocalService: {} }

test('an old turn without tools takes the agent’s, and a missing tool list is not risky', async () => {
  const { useTurnSettings } = await load(`${DIR}turnSettings.ts`)
  const agent = { id: 1, model: 'm', effort: 'high', tools: ['read', 'bash'], worktree: true }
  const h = mount(() => useTurnSettings(agent, { model: '', effort: 'low' }))
  assert.deepEqual(h.tree.value, { model: '', effort: 'low', tools: ['read', 'bash'], worktree: true })
  assert.deepEqual(h.tree.agent.tools, ['read', 'bash'])
  const { isRisky } = await load(`${DIR}agentOptions.ts`)
  assert.equal(isRisky(undefined), false)
})


test('a finished turn keeps its steps when its chat is opened again', async () => {
  let opened = 0
  const step = seq => ({ id: seq, seq, kind: 'tool_call', payload: {} })
  const streamTurn = (id, _after, on) => {  // a settled turn: every event in one chunk
    opened++
    on.steps({ steps: [step(1), step(2)], turn_status: 'running' })
    on.steps({ steps: [step(3)], turn_status: 'done' })
    on.done({ id, status: 'done', final_text: 'ok' })
    return () => {}
  }
  const { useTurnSteps } = await load(`${DIR}useTurnSteps.ts`, {
    [SERVICE]: service, '../../../services/agentsStream': { streamTurn },
  })
  const first = mount(() => useTurnSteps(82, () => {}))
  assert.deepEqual(first.tree.steps.map(s => s.seq), [1, 2, 3])
  first.unmount()
  const again = mount(() => useTurnSteps(82, () => {}))
  assert.equal(opened, 1, 'a settled turn is not fetched again')
  assert.deepEqual(again.tree.steps.map(s => s.seq), [1, 2, 3])
  assert.equal(again.tree.turn.status, 'done')
})
