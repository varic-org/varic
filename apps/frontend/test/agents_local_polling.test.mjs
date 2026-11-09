// Run: node --test apps/frontend/test/agents_local_polling.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { transformSync } from 'esbuild'

const source = readFileSync(new URL('../src/pages/DevToolsPage/AgentsLocalTab/turnPolling.ts', import.meta.url), 'utf8')
const code = transformSync(source, { loader: 'ts', format: 'esm' }).code
const { pollTurn } = await import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`)
const flush = () => new Promise(resolve => setImmediate(resolve))

function harness(reader) {
  const updates = [], errors = [], timers = []
  let settled = 0
  const stop = pollTurn(7, reader, {
    batch: (batch, turn) => updates.push({ batch, turn }),
    error: error => errors.push(error),
    settled: () => settled++,
  }, next => {
    const timer = { next, cancelled: false }
    timers.push(timer)
    return () => { timer.cancelled = true }
  })
  return { updates, errors, timers, stop, settled: () => settled }
}

for (const status of ['done', 'failed', 'cancelled']) {
  test(`cursor drains the last steps and stops at ${status}`, async () => {
    const cursors = []
    const h = harness({
      getSteps: async (id, after) => {
        assert.equal(id, 7)
        cursors.push(after)
        return { steps: [{ seq: after ? 3 : 2 }], turn_status: after ? status : 'running' }
      },
      getTurn: async () => ({ id: 7, status, final_text: 'Final answer' }),
    })
    await flush()
    assert.equal(h.timers.length, 1, 'a terminal detail must still drain steps from the running snapshot')
    h.timers[0].next()
    await flush()
    assert.deepEqual(cursors, [0, 2])
    assert.equal(h.updates.at(-1).batch.steps[0].seq, 3)
    assert.equal(h.settled(), 1)
    assert.equal(h.timers.length, 1, 'no timer is scheduled after terminal steps')
  })
}

test('queued turns poll; failed requests preserve the cursor and retry', async () => {
  const cursors = []
  const h = harness({
    getSteps: async (_, after) => {
      cursors.push(after)
      if (cursors.length === 2) throw new Error('offline')
      return { steps: [{ seq: 4 }], turn_status: 'queued' }
    },
    getTurn: async () => ({ id: 7, status: 'queued' }),
  })
  await flush()
  h.timers[0].next()
  await flush()
  assert.equal(h.errors.length, 1)
  h.timers[1].next()
  await flush()
  assert.deepEqual(cursors, [0, 4, 4])
  h.stop()
  assert.equal(h.timers.at(-1).cancelled, true)
})

test('switching turns ignores an in-flight response and schedules nothing', async () => {
  let resolve
  let details = 0
  const h = harness({
    getSteps: () => new Promise(r => { resolve = r }),
    getTurn: async () => { details++; return { id: 7, status: 'running' } },
  })
  h.stop()
  resolve({ steps: [{ seq: 1 }], turn_status: 'running' })
  await flush()
  assert.equal(details, 0)
  assert.equal(h.updates.length, 0)
  assert.equal(h.timers.length, 0)
})
