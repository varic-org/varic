// An agent's runs as its Activity table shows them: who started each, how it ended, what it used,
// and what it cost -- from today's turns, triggers and usage, with nothing invented.
//
// Run: node --test apps/frontend/test/agents_run_rows.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { loadTs } from '../test-support/ts_bundle.mjs'

const { filterRuns, runCounts, runRows, slackOrigin } = await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/runRows.ts')

const turn = (id, more = {}) => ({ id, agent_id: 3, session: id * 10, source: 'ui', prompt: 'go', status: 'done', final_text: '', error: '',
  trigger_id: null, origin: '', started_at: '2026-12-14T09:00:00Z', ended_at: '2026-12-14T09:00:40Z', ...more })
const schedule = { id: 7, agent_id: 3, agent_name: 'Fixer', kind: 'schedule', enabled: true, config: { days: ['mon', 'tue', 'wed', 'thu', 'fri'], time: '09:00' } }
const usage = (turn_id, more = {}) => ({ turn_id, session: 0, source: 'ui', status: 'done', model: 'm', input_tokens: 0, cached_input_tokens: 0,
  output_tokens: 0, cost_usd: 0.012, priced_by: 'catalog', duration_ms: 1, ended_at: '', chat_exists: true, ...more })

test('who started a run: you, the CLI, a Slack person, a trigger by what it does, the scheduled check', () => {
  const rows = runRows([
    turn(1),
    turn(2, { source: 'cli' }),
    turn(3, { source: 'trigger', origin: 'Slack #support · @alice' }),
    turn(4, { source: 'trigger', trigger_id: 7, origin: 'schedule' }),
    turn(5, { source: 'trigger', trigger_id: 99, origin: 'webhook' }),
    turn(6, { source: 'trigger', origin: 'proactive' }),
    turn(8, { source: 'trigger', origin: 'Slack DM' }),
  ], [schedule], [])
  assert.deepEqual(rows.map(r => r.by), ['You', 'CLI', '@alice in #support', 'Every weekday at 09:00', 'Trigger · webhook', 'Scheduled check', 'Slack DM'])
  assert.deepEqual(rows.map(r => r.trigger), [false, false, true, true, true, true, true])
})

test('a GitHub trigger’s run says what GitHub reported, as Usage does', () => {
  const gh = { ...schedule, id: 8, kind: 'webhook', config: { github: { event: 'pull_request', repo: 'acme/web' } } }
  const rows = runRows([turn(1, { source: 'trigger', trigger_id: 8, origin: 'GitHub PR #482' }),
    turn(2, { source: 'trigger', trigger_id: 8, origin: 'test' })], [gh], [])
  assert.deepEqual(rows.map(r => r.by), ['GitHub PR #482', 'GitHub · pull request opened in acme/web'])
})

test('a run a person started by hand from a webhook trigger says Run with, not Webhook', () => {
  const hook = { ...schedule, id: 9, kind: 'webhook', config: { prompt: 'Fix {{pull_request.html_url}}' } }
  const rows = runRows([turn(1, { source: 'trigger', trigger_id: 9, origin: 'Run with https://github.com/acme/web/pull/7' }),
    turn(2, { source: 'trigger', trigger_id: 9, origin: 'webhook' })], [hook], [])
  assert.deepEqual(rows.map(r => r.by), ['Run with https://github.com/acme/web/pull/7', 'Webhook'])
})

test('a run a person started outside the app names them with what they started it from', () => {
  const rows = runRows([turn(1, { source: 'trigger', origin: 'Chrome extension build #3', by: 'Asha' }),
    turn(2, { source: 'trigger', trigger_id: 7, origin: 'schedule', by: 'Asha' })], [schedule], [])
  assert.deepEqual(rows.map(r => r.by), ['Asha · Chrome extension build #3', 'Every weekday at 09:00'])
})

test('a build that failed is a failed run, with why, and counts as one', () => {
  const why = 'Build failed: The agent changed code but did not open a pull request.'
  const rows = runRows([turn(1, { source: 'trigger', final_text: 'All done', build_failed: why }),
    turn(2, { source: 'trigger', final_text: 'All done' }),
    turn(3, { status: 'cancelled', build_failed: 'Build failed: This build was stopped before it finished.' })], [], [])
  assert.deepEqual(rows.map(r => [r.status, r.outcome]), [['failed', why], ['done', 'All done'], ['cancelled', 'Stopped']])
  assert.equal(runCounts(rows).failed, 1)
  assert.deepEqual(filterRuns(rows, 'failed').map(r => r.id), [1])
})

test('the outcome is the answer’s first plain line, else what happened', () => {
  const said = s => runRows([turn(1, s)], [], [])[0].outcome
  assert.equal(said({ final_text: '\n## **Posted** the notes\nmore' }), 'Posted the notes')
  assert.equal(said({ status: 'failed', error: 'npm test exit 1\ntrace' }), 'Failed: npm test exit 1')
  assert.equal(said({ status: 'failed' }), 'Failed')
  assert.equal(said({ status: 'running' }), 'Working…')
  assert.equal(said({ status: 'running', waiting: true }), 'Needs approval')
  assert.equal(said({ status: 'queued' }), 'Queued, waiting to start')
  assert.equal(said({ status: 'cancelled' }), 'Stopped')
  assert.equal(said({ final_text: '' }), 'No answer')
  assert.equal(said({ final_text: 'NOTHING needs attention' }), 'Nothing to raise')
})

test('tokens and cached come from the turn; cached only when the vendor said', () => {
  const [plain, cached, none] = runRows([turn(1, { usage: { input: 3800, output: 120 } }),
    turn(2, { usage: { input: 1000, cached: 410, output: 80 } }), turn(3)], [], [])
  assert.deepEqual([plain.input, plain.output, plain.cachedPct], [3800, 120, null])
  assert.equal(cached.cachedPct, 41)
  assert.deepEqual([none.input, none.output], [null, null])
})

test('cost is the usage report’s for that turn, else unknown and said why', () => {
  const [priced, unpriced, older] = runRows([turn(1), turn(2), turn(3)], [], [usage(1), usage(2, { cost_usd: null, priced_by: 'none' })])
  assert.deepEqual([priced.cost, priced.costTip], [0.012, ''])
  assert.equal(unpriced.cost, null)
  assert.match(unpriced.costTip, /No price/)
  assert.equal(older.cost, null)
  assert.match(older.costTip, /25 most recent runs of the last 7 days/)
  const running = runRows([turn(4, { status: 'running' })], [], [])[0]
  assert.deepEqual([running.cost, running.costTip], [null, ''])
})

test('filters and counts: all, failed, started by a trigger', () => {
  const rows = runRows([turn(1), turn(2, { status: 'failed' }), turn(3, { source: 'trigger', origin: 'schedule' }),
    turn(4, { source: 'trigger', origin: 'webhook', status: 'failed' })], [], [])
  assert.deepEqual(runCounts(rows), { all: 4, failed: 2, trigger: 2 })
  assert.deepEqual(filterRuns(rows, 'failed').map(r => r.id), [2, 4])
  assert.deepEqual(filterRuns(rows, 'trigger').map(r => r.id), [3, 4])
  assert.equal(filterRuns(rows, 'all').length, 4)
})

test('a Slack origin reads its channel and person', () => {
  assert.deepEqual(slackOrigin('Slack #eng · @bo'), { channel: '#eng', who: '@bo' })
  assert.deepEqual(slackOrigin('Slack DM'), { channel: 'DM', who: '' })
  assert.equal(slackOrigin('schedule'), null)
})
