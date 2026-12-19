import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { transformSync } from 'esbuild'

const source = readFileSync(new URL('../src/pages/DevToolsPage/AgentsLocalTab/turnPresentation.ts', import.meta.url), 'utf8')
const code = transformSync(source, { loader: 'ts', format: 'esm' }).code
const { pairSteps, elapsed, payloadText, stepCount } = await import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`)
const step = (id, kind, payload, name = 'read') => ({ id, seq: id, kind, payload, name, created_at: '2026-09-25T09:00:00Z' })

test('concurrent tool results pair by ID rather than arrival order', () => {
  const steps = [step(1, 'tool_call', { id: 'a', args: { path: 'a.txt' } }),
    step(2, 'tool_call', { id: 'b', args: { path: 'b.txt' } }),
    step(3, 'tool_result', { id: 'b', text: 'B', error: true }),
    step(4, 'tool_result', { id: 'a', text: 'A' })]
  const rows = pairSteps(steps, '')
  assert.equal(rows.length, 2)
  assert.equal(rows[0].result.payload.text, 'A')
  assert.equal(rows[1].result.payload.text, 'B')
  assert.equal(rows[1].result.payload.error, true)
  assert.equal(rows[0].next.id, 2, 'duration uses consecutive event timestamps')
})

test('standalone results and errors stay visible, final answer is not duplicated', () => {
  const rows = pairSteps([step(1, 'tool_result', { text: 'changed a.txt' }, 'file_change'),
    step(2, 'error', { message: 'engine stopped' }), step(3, 'model_text', { text: 'Answer' })], 'Answer')
  assert.deepEqual(rows.map(r => r.step.kind), ['tool_result', 'error'])
  assert.equal(payloadText(rows[1].step.payload), 'engine stopped')
})

test('pending calls remain unpaired and one result cannot satisfy two calls', () => {
  const rows = pairSteps([step(1, 'tool_call', { args: {} }), step(2, 'tool_call', { args: {} }),
    step(3, 'tool_result', { text: 'done' })], '')
  assert.equal(rows[0].result.id, 3)
  assert.equal(rows[1].result, undefined)
})

test('one step is singular', () => {
  assert.equal(stepCount(1), '1 step')
  assert.equal(stepCount(6), '6 steps')
})

test('short step durations retain tenths and queued turns have no elapsed time', () => {
  assert.equal(elapsed(null), '')
  assert.equal(elapsed('2026-09-25T09:00:00Z', '2026-09-25T09:00:00.100Z'), '0.1s')
  assert.equal(elapsed('2026-09-25T09:00:00Z', '2026-09-25T09:03:12Z'), '3m 12s')
})

const triggerSource = readFileSync(new URL('../src/pages/DevToolsPage/AgentsLocalTab/triggerPresentation.ts', import.meta.url), 'utf8')
const triggerCode = transformSync(triggerSource, { loader: 'ts', format: 'esm' }).code
const { latestFailures, scheduleLabel, stamp, triggerLabel, triggerName } = await import(`data:text/javascript;base64,${Buffer.from(triggerCode).toString('base64')}`)

test('failure indicators use only the latest fire per trigger regardless of response order', () => {
  const fire = (trigger_id, turn_id, status, hour) => ({ trigger_id, turn_id, status, started_at: `2026-09-25T${hour}:00:00Z` })
  const failures = latestFailures([
    fire(1, 1, 'failed', '09'), fire(2, 2, 'done', '09'), fire(1, 3, 'done', '10'),
    fire(2, 4, 'failed', '10'), fire(3, 5, 'failed', '11'), fire(3, 6, 'running', '11'),
  ])
  assert.deepEqual([...failures], [2])
  assert.equal(latestFailures([]).size, 0)
})

test('a schedule has one wording on the chip, the list and the form preview', () => {
  const weekdays = { days: ['mon', 'tue', 'wed', 'thu', 'fri'], time: '09:17' }
  assert.equal(triggerLabel({ kind: 'schedule', config: weekdays }), 'Every weekday at 09:17')
  assert.equal(scheduleLabel(weekdays), 'Every weekday at 09:17')
  for (const [cron, want] of [['0 9 * * *', 'Every day at 09:00'], ['30 8 * * 1-5', 'Every weekday at 08:30'], ['0 7 * * 0,6', 'Every Sat, Sun at 07:00'],
    ['0 * * * *', 'Every hour'], ['*/10 * * * *', 'Every 10 min'], ['0 */4 * * *', 'Every 4 h'], ['*/45 * * * *', 'Cron */45 * * * *'], ['0 9 1 * *', 'Cron 0 9 1 * *']])
    assert.equal(scheduleLabel({ cron }), want)
  assert.equal(triggerLabel({ kind: 'schedule', config: { days: ['mon', 'fri'], time: '09:00' } }), 'Every Mon, Fri at 09:00')
  assert.equal(triggerLabel({ kind: 'schedule', config: { every: 120 } }), 'Every 2 h')
  assert.equal(triggerLabel({ kind: 'mention', config: { channel_name: 'eng' } }), '@varic in #eng')
  assert.equal(triggerLabel({ kind: 'mention', config: { channel_name: 'eng' } }, 'varic-local'), '@varic-local in #eng')
  assert.equal(triggerLabel({ kind: 'watch', config: { channel_id: 'C1', channel_name: 'alerts' } }), 'Watching #alerts')
  assert.equal(triggerLabel({ kind: 'watch', config: { prompt: 'x' } }), 'Watching a channel not chosen yet')
})

test('triggers alike are named apart by number, then prompt', () => {
  const t = (id, prompt) => ({ id, kind: 'webhook', agent_name: 'Bot', config: { prompt } })
  assert.equal(triggerName(t(1, 'Triage it')), 'Webhook for Bot, trigger 1: Triage it')
  assert.notEqual(triggerName(t(1, 'Triage it')), triggerName(t(2, 'Triage it')))
  assert.equal(triggerName(t(1, '')), 'Webhook for Bot, trigger 1')
})

test('a time that is not today shows its date', () => {
  const now = new Date(2026, 9, 6, 11, 0)
  assert.doesNotMatch(stamp(new Date(2026, 9, 6, 10, 55).toISOString(), now), /Oct/)
  assert.match(stamp(new Date(2026, 9, 4, 22, 47).toISOString(), now), /Oct/)
  assert.match(stamp(new Date(2027, 0, 1, 3, 0).toISOString(), now), /Jan/)
  assert.equal(stamp(null, now), '')
})
