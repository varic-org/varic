// Create via AI asks the model the person picked, by the id the server knows it by: a gateway's
// model keeps its provider, though no list row names it. Sending the same message again after a
// failure asks again, and never shows it twice.
// Run: node --test apps/frontend/test/agent_ai_model.test.mjs
import { test, beforeEach } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { load, mount } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/AgentsLocalTab/AiCreate/', import.meta.url))
const typedId = await loadTs('../src/components/ModelPicker/typedId.ts')
globalThis.window ??= globalThis
const store = new Map()
globalThis.sessionStorage = { getItem: k => store.get(k) ?? null, setItem: (k, v) => store.set(k, v), removeItem: k => store.delete(k) }
globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} }
beforeEach(() => store.clear())

const AGENT = { id: 9, name: 'A', instructions: '', project_id: null, workspace_id: 4 }
const row = (provider, id) => ({ provider, id, capabilities: [] })
const ROWS = [row('anthropic', 'claude-x'), row('endpoint', 'endpoint/qwen')]
const OWN = 'deepseek/deepseek-v4.1-flash'
const STORED = `openrouter/${OWN}`
const ANSWER = { text: 'ok', raw: 'ok', questions: null, draft: null, needs: [], connected: [], problems: [], model: 'm' }
const pick = (provider, model) => ({ provider, model, effort: '' })

/** The composer on a chat that keeps the model it is told. `first`: the model it opens with. */
async function composer(first, { fallback = '', connected = ['anthropic', 'endpoint', 'openrouter'] } = {}) {
  let picked
  const chat = { typing: '', setTyping() {}, busy: false, model: first, setModel: m => { chat.model = m } }
  const { Composer } = await load(`${DIR}Composer.tsx`, {
    '../../../../components/ModelPicker/typedId': typedId,
    '../agentModels': { useAgentModelPicker: args => { picked = args.onChange; return { models: ROWS, connectedProviders: connected } } },
    '../../../../services': { devtoolsService: { listHarnesses: async () => ({ chat_default_model: fallback }) } } })
  const h = mount(Composer, { chat, agent: AGENT, placeholder: '', inputRef: {} })
  await h.settle()
  return { chat, h, choose: p => picked(p) }
}
const NONE = { pick: pick('', ''), id: '' }

test('a picked model is sent by the id the server knows: a gateway’s and a typed one with the provider', async () => {
  const { chat, choose } = await composer({ pick: pick('anthropic', 'claude-x'), id: 'claude-x' })
  for (const [p, id] of [[pick('openrouter', OWN), STORED], [pick('openrouter', 'openrouter/auto'), 'openrouter/openrouter/auto'],
    [pick('openai', 'gpt-new'), 'openai/gpt-new'], [pick('endpoint', 'qwen'), 'endpoint/qwen'], [pick('anthropic', 'claude-x'), 'claude-x']]) {
    choose(p)
    assert.deepEqual(chat.model, { pick: p, id })
  }
})

test('a chat saved with the id missing its provider is put right when it opens', async () => {
  const { chat } = await composer({ pick: pick('openrouter', OWN), id: OWN })
  assert.equal(chat.model.id, STORED)
})

test('it opens on the default model when that is a gateway’s, and on another only when its provider is not connected', async () => {
  const { chat } = await composer(NONE, { fallback: STORED })
  assert.deepEqual(chat.model, { pick: pick('openrouter', OWN), id: STORED })
  const without = await composer(NONE, { fallback: STORED, connected: ['anthropic'] })
  assert.equal(without.chat.model.id, 'claude-x')
})

/** The chat whose first `fails` turns are refused. */
async function chat(fails) {
  const turns = []
  const { useAiCreate } = await load(`${DIR}useAiCreate.ts`, {
    '../../../../services/agentsDraftService': { agentsDraftService: { turn: async b => { turns.push(b.messages.map(m => m.text)); if (turns.length <= fails) throw new Error('no'); return ANSWER } } },
    '../../../../services/agentsLocalService': {}, '../../../../services/agentsTriggerService': {}, '../../../../utils/apiError': { extractError: (e, s) => s } })
  const h = mount(useAiCreate, { agent: AGENT, triggers: [], kept: false, form: () => ({ name: 'A', instructions: '' }),
    onSaved() {}, onTriggersChanged() {}, onFill() {}, onFilled() {} })
  const send = async text => { h.tree.send(text); await h.settle() }
  return { h, turns, send }
}

test('the same message sent again after a failure is asked again and shown once', async () => {
  const { h, turns, send } = await chat(1)
  await send('watch errors')
  assert.ok(h.tree.error)
  await send('watch errors')
  assert.deepEqual(turns, [['watch errors'], ['watch errors']])
  assert.deepEqual(h.tree.messages.map(m => m.role), ['user', 'assistant'])
  assert.equal(h.tree.error, '')
})

test('a different message after a failure, and the same one after an answer, are both kept', async () => {
  const { h, send } = await chat(1)
  await send('watch errors'); await send('in #alerts'); await send('in #alerts')
  assert.deepEqual(h.tree.messages.map(m => m.text), ['watch errors', 'in #alerts', 'ok', 'in #alerts', 'ok'])
})
