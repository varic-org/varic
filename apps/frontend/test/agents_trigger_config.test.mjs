// What a trigger saves and when it may be saved, apart from the form that edits it: the Triggers
// page's form and the inspector's builder share one body and one validity rule.
//
// Run: node --test apps/frontend/test/agents_trigger_config.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { loadTs } from '../test-support/ts_bundle.mjs'

const { triggerBody, triggerValid } = await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/triggerConfig.ts')

const config = { days: ['mon', 'tue', 'wed', 'thu', 'fri'], time: '09:00', tz: 'Europe/Berlin', prompt: 'Check in', words: [' down ', ''],
  channel_id: 'C1', channel_name: 'ops', skip_others: true, only_words: true, every: 30, cron: ' */10 * * * * ', continue: true }

test('a schedule saves its zone, prompt and one way of saying when', () => {
  assert.deepEqual(triggerBody({ kind: 'schedule', agentId: 3, config, when: 'time' }), { agent_id: 3, kind: 'schedule', enabled: true,
    config: { tz: 'Europe/Berlin', prompt: 'Check in', continue: true, days: config.days, time: '09:00' } })
  assert.deepEqual(triggerBody({ kind: 'schedule', agentId: 3, config, when: 'repeat' }).config,
    { tz: 'Europe/Berlin', prompt: 'Check in', continue: true, every: 30 })
  assert.deepEqual(triggerBody({ kind: 'schedule', agentId: 3, config, when: 'cron' }).config,
    { tz: 'Europe/Berlin', prompt: 'Check in', continue: true, cron: '*/10 * * * *' })
})

test('Slack kinds save their channel; words only where they count; a watch its prompt', () => {
  const slack = { channel_id: 'C1', channel_name: 'ops', skip_others: true }
  assert.deepEqual(triggerBody({ kind: 'mention', agentId: 3, config, when: 'time' }).config, slack)
  assert.deepEqual(triggerBody({ kind: 'match', agentId: 3, config, when: 'time' }).config, { ...slack, words: ['down'], quiet: false })
  assert.deepEqual(triggerBody({ kind: 'watch', agentId: 3, config, when: 'time' }).config,
    { ...slack, words: ['down'], quiet: false, prompt: 'Check in', only_words: true, own_chats: false })
  assert.deepEqual(triggerBody({ kind: 'watch', agentId: 3, config: { ...config, quiet: true, own_chats: true }, when: 'time' }).config,
    { ...slack, words: ['down'], quiet: true, prompt: 'Check in', only_words: true, own_chats: true })
  assert.deepEqual(triggerBody({ kind: 'webhook', agentId: 3, config, when: 'time' }).config, { prompt: 'Check in' })
})

test('a router belongs to its first route’s agent and keeps its own model; approvals ride along', () => {
  const routes = [{ name: 'Billing', agent_id: 9 }]
  const body = triggerBody({ kind: 'router', agentId: 3, config: { ...config, routes, model: 'm', approvals: 'auto' }, when: 'time' })
  assert.equal(body.agent_id, 9)
  assert.deepEqual(body.config, { approvals: 'auto', channel_id: 'C1', channel_name: 'ops', skip_others: true, routes, model: 'm' })
  assert.equal(triggerBody({ kind: 'router', agentId: 3, config: { channel_id: '*' }, when: 'time' }).agent_id, 3)
})

test('what makes each kind ready to save', () => {
  const ok = (kind, more = {}, when = 'time', slackReady = true) =>
    !!triggerValid({ kind, agentId: 3, config: { ...config, ...more }, when, slackReady })
  assert.ok(ok('schedule'))
  assert.equal(ok('schedule', { prompt: '  ' }), false, 'a schedule says what to do')
  assert.equal(ok('schedule', { days: [] }), false)
  assert.equal(ok('schedule', { every: 4 }, 'repeat'), false, 'five minutes at the least')
  assert.ok(ok('schedule', {}, 'repeat'))
  assert.equal(ok('schedule', { cron: '* * *' }, 'cron'), false)
  assert.ok(ok('schedule', {}, 'cron'))
  assert.ok(ok('webhook', { prompt: '' }), 'a webhook can take its prompt from the body')
  assert.ok(ok('mention'))
  assert.equal(ok('mention', {}, 'time', false), false, 'Slack must be listening')
  assert.equal(ok('match', { words: [' '] }), false)
  assert.equal(ok('watch', { prompt: '' }), false)
  assert.equal(ok('router', { routes: [] }), false)
  assert.ok(ok('router', { routes: [{ name: 'Billing', agent_id: 9 }] }))
  assert.equal(ok('router', { routes: [{ name: ' ', agent_id: 9 }] }), false)
  assert.equal(!!triggerValid({ kind: 'schedule', agentId: 0, config, when: 'time', slackReady: true }), false, 'an agent runs it')
})

test('a match, watch or router in a Teams channel saves it and is valid once a chat app listens', () => {
  const teams = { channel_id: '19:ops@thread.tacv2', channel_name: 'Engineering › Ops', words: ['down'], prompt: 'Check in', routes: [{ name: 'a', agent_id: 3 }] }
  for (const kind of ['match', 'watch', 'router']) {
    assert.equal(triggerBody({ kind, agentId: 3, config: teams, when: 'time' }).config.channel_id, '19:ops@thread.tacv2', kind)
    assert.equal(triggerValid({ kind, agentId: 3, config: teams, when: 'time', slackReady: true }), true, kind)
    assert.equal(triggerValid({ kind, agentId: 3, config: teams, when: 'time', slackReady: false }), false, kind)
  }
})

test('an Anywhere trigger keeps the chat app it is limited to; a named channel needs none', () => {
  const anywhere = { channel_id: '*', channel_name: '', app: 'teams' }
  assert.equal(triggerBody({ kind: 'mention', agentId: 3, config: anywhere, when: 'time' }).config.app, 'teams')
  assert.equal('app' in triggerBody({ kind: 'mention', agentId: 3, config: { ...anywhere, channel_id: 'C1' }, when: 'time' }).config, false)
  assert.equal('app' in triggerBody({ kind: 'mention', agentId: 3, config: { channel_id: '*' }, when: 'time' }).config, false)
})
