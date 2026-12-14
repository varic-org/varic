// An agent's Activity reads its runs a page at a time: the poll asks only for the newest page,
// "Show older runs" reads the page below the oldest loaded run, the poll keeps those older rows,
// and a hidden window is not polled until it shows again.
//
// Run: node --test apps/frontend/test/agents_activity_paging.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { load, mount } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

globalThis.window ??= globalThis
const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/AgentsLocalTab/', import.meta.url))
const turn = id => ({ id, session: 1, status: 'done', usage: {} })

function server(total) {
  let newest = total
  const calls = []
  const agentTurns = async (_id, page) => {
    calls.push(page)
    const ids = Array.from({ length: newest }, (_, i) => newest - i).filter(id => page.before === undefined || id < page.before)
    return ids.slice(0, page.limit).map(turn)
  }
  return { calls, add: () => { newest++ }, service: { agentTurns, usage: async () => ({ totals: {}, recent: [] }) } }
}

async function hook(service) {
  const listeners = {}
  globalThis.document = { hidden: false, addEventListener: (e, f) => { listeners[e] = f }, removeEventListener: e => { delete listeners[e] } }
  const { useAgentActivity } = await load(`${DIR}useAgentActivity.ts`, {
    '../../../services/agentsLocalService': { agentsLocalService: service },
    './agentsCache': await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/agentsCache.ts'),
  })
  const h = mount(p => useAgentActivity(p.agent), { agent: { id: Math.random(), project_id: 2 } })
  await h.settle()
  return { h, listeners }
}

test('only the newest page is polled; older pages load on demand and survive the poll', async t => {
  t.mock.timers.enable({ apis: ['setInterval'] })
  const s = server(125)
  const { h } = await hook(s.service)
  assert.deepEqual(s.calls, [{ limit: 51 }], 'the newest 50, and one more to know there are older')
  assert.equal(h.tree.turns.length, 50)
  assert.equal(h.tree.more, true)

  const added = await h.tree.loadOlder()
  await h.settle()
  assert.deepEqual(s.calls.at(-1), { limit: 51, before: 76 })
  assert.deepEqual(added, Array.from({ length: 50 }, (_, i) => 75 - i))
  assert.equal(h.tree.turns.length, 100)
  assert.equal(h.tree.more, true)

  s.add()
  t.mock.timers.tick(8000)
  await h.settle()
  assert.deepEqual(s.calls.at(-1), { limit: 51 }, 'the poll stays bounded')
  assert.deepEqual(h.tree.turns.map(r => r.id), Array.from({ length: 101 }, (_, i) => 126 - i), 'a new run on top, nothing lost below')
  assert.equal(h.tree.more, true)

  await h.tree.loadOlder()
  await h.settle()
  assert.equal(h.tree.turns.length, 126)
  assert.equal(h.tree.more, false)
  h.unmount()
})

test('a hidden window skips poll ticks and reads again when it shows', async t => {
  t.mock.timers.enable({ apis: ['setInterval'] })
  const s = server(3)
  const { h, listeners } = await hook(s.service)
  assert.equal(s.calls.length, 1)
  assert.equal(h.tree.more, false)
  document.hidden = true
  t.mock.timers.tick(8000 * 3)
  await h.settle()
  assert.equal(s.calls.length, 1, 'no reads while hidden')
  document.hidden = false
  listeners.visibilitychange()
  await h.settle()
  assert.equal(s.calls.length, 2, 'read once on showing again')
  h.unmount()
})

test('a reload after an action shows what the server says now, not an older poll still on its way', async t => {
  t.mock.timers.enable({ apis: ['setInterval'] })
  let answer = [turn(1)], pending = null
  const service = { usage: async () => ({ totals: {}, recent: [] }), agentTurns: () => pending ?? Promise.resolve(answer) }
  const { h } = await hook(service)
  const poll = {}
  pending = new Promise(r => { poll.resolve = r })
  t.mock.timers.tick(8000)
  pending = null
  answer = [turn(2), turn(1)]
  await h.tree.reload()
  await h.settle()
  assert.deepEqual(h.tree.turns.map(r => r.id), [2, 1], 'the reload asks again instead of joining the poll')
  poll.resolve([turn(1)])
  await h.settle()
  assert.deepEqual(h.tree.turns.map(r => r.id), [2, 1], 'the older poll is dropped')
  h.unmount()
})
