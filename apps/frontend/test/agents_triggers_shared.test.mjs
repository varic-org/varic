// The Agents page shares one list of triggers: a switch counts from the press, a refused one goes
// back, and a list asked for before a save never undoes it.
//
// Run: node --test apps/frontend/test/agents_triggers_shared.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { load, mount } from '../test-support/hook_runtime.mjs'

globalThis.window ??= globalThis
const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/AgentsLocalTab/', import.meta.url))
const trigger = enabled => ({ id: 7, agent_id: 3, kind: 'schedule', enabled, config: {} })
const later = () => { const p = {}; p.done = new Promise((ok, no) => Object.assign(p, { ok, no })); return p }

async function page(t, service) {
  t.mock.timers.enable({ apis: ['setInterval'] })
  const { useTriggers } = await load(`${DIR}useTriggers.ts`, {
    '../../../services/agentsTriggerService': { agentsTriggerService: { fires: async () => [], ...service } },
    './triggerPresentation': { latestFailures: () => new Set() },
  })
  const h = mount(() => useTriggers(1), {})
  await h.settle()
  return { h, on: () => h.tree.triggers[0].enabled }
}

test('a trigger is off for the whole page while its save is on the way, and after', async t => {
  const save = later()
  const { h, on } = await page(t, { list: async () => [trigger(true)], update: () => save.done })
  const flipped = h.tree.flip(7, false)
  await h.settle()
  assert.equal(on(), false, 'off from the press')
  t.mock.timers.tick(5000)
  await h.settle()
  assert.equal(on(), false, 'a poll that still reads it on does not turn it back')
  save.ok(trigger(false))
  await flipped
  await h.settle()
  assert.equal(on(), false)
})

test('a refused switch goes back and says so to who pressed it', async t => {
  const { h, on } = await page(t, { list: async () => [trigger(true)], update: async () => { throw new Error('no') } })
  await assert.rejects(h.tree.flip(7, false))
  await h.settle()
  assert.equal(on(), true)
})

test('a list asked for before the save, and answered after it, is dropped; the next one counts', async t => {
  const slow = later()
  const lists = [async () => [trigger(true)], () => slow.done, async () => [trigger(true)]]
  const { h, on } = await page(t, { list: () => lists.shift()(), update: async () => trigger(false) })
  t.mock.timers.tick(5000)
  await h.tree.flip(7, false)
  slow.ok([trigger(true)])
  await h.settle()
  assert.equal(on(), false)
  t.mock.timers.tick(5000)
  await h.settle()
  assert.equal(on(), true, 'turned on again elsewhere')
})
