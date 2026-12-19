// Create via AI: what applying a proposed setup changes, and how a multi-select answer travels.
// Run: node --test apps/frontend/test/agentDraftApply.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'

const { loadTs } = await import('../test-support/ts_bundle.mjs')
const { applyDraft, changedSections, toQuestions } = await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/AiCreate/applyDraft.ts')
const { composeAnswersFence, decodeQuestionsFence } = await loadTs('../src/pages/DevToolsPage/ChatTab/helpers.ts')
const { compose, readyToSend } = await loadTs('../src/pages/DevToolsPage/ChatTab/questionChoices.ts')

const draft = (more = {}) => ({ name: 'PR reviewer', summary: 'Reviews PRs.', instructions: 'Review each new PR.', tools: ['read', 'grep'],
  repos: ['acme/web'], sources: { ids: [], change: [] }, network: true, sandbox: true, worktree: false, approvals: 'ask', effort: '',
  model: '', rules: [], triggers: [{ kind: 'webhook', config: { github: { event: 'pull_request', repo: 'acme/web' } } }], ...more })
const agent = { id: 7, name: 'Untitled agent', instructions: '', model: 'm1', provider: 'p', project_id: 2, tools: ['read', 'ls', 'find', 'grep'],
  workdir: '', effort: '', repos: [], sources: { ids: null, change: [] }, network: true, sandbox: true, worktree: false, rules: [] }

test('a draft becomes one patch and the triggers the agent lacks', () => {
  const { patch, triggers } = applyDraft(draft(), agent, [])
  assert.equal(patch.name, 'PR reviewer')
  assert.equal(patch.instructions, 'Review each new PR.')
  assert.deepEqual(patch.repos, ['acme/web'])
  assert.equal('model' in patch, false, 'an empty model keeps the agent’s')
  assert.deepEqual(triggers, [{ agent_id: 7, kind: 'webhook', config: { github: { event: 'pull_request', repo: 'acme/web' } }, enabled: false }], 'off until Save and start')
})

test('Keep mine keeps the person’s instructions; a trigger already there is not made twice', () => {
  const d = draft()
  const { patch, triggers } = applyDraft(d, agent, d.triggers, true)
  assert.equal('instructions' in patch, false)
  assert.deepEqual(triggers, [])
})

test('a Slack trigger with no channel is never made', () => {
  const { triggers } = applyDraft(draft({ triggers: [{ kind: 'mention', config: {} }, { kind: 'match', config: { channel_id: 'C1', words: ['x'] } }] }), agent, [])
  assert.deepEqual(triggers.map(t => t.kind), ['match'])
})

test('the sections an apply changed', () => {
  const { patch } = applyDraft(draft({ model: 'm2' }), agent, [])
  assert.deepEqual(changedSections(agent, patch, 1).sort(), ['Can touch', 'Model', 'Sources', 'Starts when'])
  assert.deepEqual(changedSections(agent, { network: true }, 0), [])
})

test('server questions get positional option ids and keep every recommendation, with a reason or without', () => {
  const [q] = toQuestions([{ id: '', text: 'Which repos?', multi: true, options: [
    { label: 'acme/web', recommended: true, evidence: 'Most PRs' }, { label: 'acme/api', recommended: true, evidence: '' }] }])
  assert.equal(q.id, 'q1')
  assert.equal(q.multi, true)
  assert.deepEqual(q.options.map(o => [o.id, o.recommended]), [['a', true], ['b', true]])
})

test('a multi-select answer is a list of option ids in the answers fence', () => {
  const qs = [{ id: 'q1', text: 'Repos?', multi: true, options: [{ id: 'a', label: 'web' }, { id: 'b', label: 'api' }] },
    { id: 'q2', text: 'Approve?', multi: false, options: [{ id: 'a', label: 'Ask' }, { id: 'b', label: 'Auto' }] }]
  const choices = { q1: { kind: 'options', ids: ['a', 'b'] }, q2: { kind: 'option', id: 'b' } }
  assert.equal(readyToSend(qs, choices), true)
  assert.equal(readyToSend(qs, { ...choices, q1: { kind: 'options', ids: [] } }), false)
  const answers = compose(qs, choices)
  const fence = composeAnswersFence(answers)
  assert.deepEqual(JSON.parse(fence.split('\n')[1]), { answers: [{ id: 'q1', option: ['a', 'b'] }, { id: 'q2', option: 'b' }] })
})

test('the questions fence keeps `multi` when it says so, and only then', () => {
  const block = multi => '```varic-questions\n' + JSON.stringify({ questions: [{ text: 'Q?', ...multi, options: [{ label: 'x' }, { label: 'y' }] }] }) + '\n```'
  assert.equal(decodeQuestionsFence(block({ multi: true })).questions[0].multi, true)
  assert.equal('multi' in decodeQuestionsFence(block({})).questions[0], false)
})

test('a re-apply replaces the triggers the last apply made, and only those', () => {
  const hook = { kind: 'webhook', config: { github: { event: 'pull_request', repo: 'acme/web' } } }
  const daily = { kind: 'schedule', config: { prompt: 'sum up', time: '09:00' } }
  const made = [{ id: 1, kind: 'webhook', config: { ...hook.config, secret_set: true }, asked: hook.config },
    { id: 2, kind: 'schedule', config: { prompt: 'old', every: 60 }, asked: { prompt: 'old', every: 60 } }]
  const mine = { id: 3, kind: 'schedule', config: { prompt: 'mine', every: 30 } }
  const existing = [{ id: 1, kind: 'webhook', config: made[0].config }, { id: 2, kind: 'schedule', config: made[1].config }, mine]
  const { triggers, keep, remove } = applyDraft(draft({ triggers: [hook, daily] }), agent, existing, false, made)
  assert.deepEqual(keep.map(m => m.id), [1], 'the same webhook stays, its URL with it')
  assert.deepEqual(remove.map(m => m.id), [2], 'the schedule it replaced goes')
  assert.deepEqual(triggers.map(t => t.config.prompt), ['sum up'])
})

test('a trigger the person changed after an apply is theirs and stays', () => {
  const made = [{ id: 2, kind: 'schedule', config: { prompt: 'old', every: 60 }, asked: { prompt: 'old', every: 60 } }]
  const existing = [{ id: 2, kind: 'schedule', config: { prompt: 'edited', every: 60 } }]
  const { remove, keep } = applyDraft(draft({ triggers: [] }), agent, existing, false, made)
  assert.deepEqual([remove, keep], [[], []])
})

test('a trigger the person turned on after an apply is theirs and stays', () => {
  const config = { prompt: 'old', every: 60 }
  const { remove } = applyDraft(draft({ triggers: [] }), agent, [{ id: 2, kind: 'schedule', config, enabled: true }], false, [{ id: 2, kind: 'schedule', config, asked: config }])
  assert.deepEqual(remove, [])
})

test('the card and the trigger list say when a Slack trigger is quiet or gives each message a chat', async () => {
  const { slackManner } = await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/triggerPresentation.ts')
  assert.equal(slackManner({ kind: 'watch', config: {} }), '')
  assert.match(slackManner({ kind: 'watch', config: { own_chats: true } }), /chat per message, answered/)
  assert.match(slackManner({ kind: 'watch', config: { own_chats: true, quiet: true } }), /chat per message; works quietly/)
  assert.match(slackManner({ kind: 'match', config: { quiet: true } }), /^Works quietly/)
  assert.equal(slackManner({ kind: 'mention', config: { quiet: true } }), '', 'a mention always answers')
})

test('a setup in progress is kept for the session, per agent, until cleared', async () => {
  const store = new Map()
  globalThis.sessionStorage = { getItem: k => store.get(k) ?? null, setItem: (k, v) => store.set(k, v), removeItem: k => store.delete(k) }
  const { readSaved, writeSaved, clearSaved, readSetup, writeSetup } = await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/AiCreate/saved.ts')
  writeSetup(9)
  writeSaved(9, { form: { name: 'N', instructions: 'I' } })
  writeSaved(9, { open: true })
  assert.equal(readSetup(), 9)
  assert.deepEqual(readSaved(9), { form: { name: 'N', instructions: 'I' }, open: true })
  assert.deepEqual(readSaved(8), {})
  clearSaved(9); writeSetup(null)
  assert.deepEqual([readSaved(9), readSetup()], [{}, null])
  delete globalThis.sessionStorage
})
