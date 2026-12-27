// The composer and the failure card change one chat's turn, not the agent: what they offer must
// be what that turn can run.
// Run: node --test apps/frontend/test/agents_turn_controls.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, load, mount, text } from '../test-support/hook_runtime.mjs'
import { agentModels } from '../test-support/agent_picker.mjs'

globalThis.window ??= globalThis
const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/AgentsLocalTab/', import.meta.url))
const ROWS = [{ id: 'claude-x', name: 'Claude X', provider: 'anthropic' }, { id: 'gpt-x', name: 'GPT X', provider: 'openai' }]
const modules = async () => ({
  '../../../services/agentsLocalService': { agentsLocalService: { sandbox: async () => ({ image: true, ready: true }) }, onBox: () => false },
  '../../../utils/apiError': { extractError: (_e, fallback) => fallback },
  './agentModels': await agentModels({ rows: ROWS }),
})
const agent = (more = {}) => ({ id: 3, name: 'Fixer', project_id: 2, workspace_id: 4, provider: 'anthropic', model: 'claude-x', effort: '',
  instructions: '', tools: ['read'], workdir: 'C:\\code\\todo', network: true, sandbox: true, worktree: false, rules: [], ...more })
const picker = tree => all(tree, 'ModelPicker')[0]

test('the composer offers only the models of the agent’s own provider', async () => {
  const { TurnComposer } = await load(`${DIR}TurnComposer.tsx`, await modules())
  const h = mount(TurnComposer, { agent: agent(), blocked: '', onUpdate: async () => {}, onSend: async () => {} })
  await h.settle()
  assert.deepEqual(picker(h.tree).props.models.map(m => m.id), ['claude-x'])
})

test('a new chat offers Worktree only to an agent on a project', async () => {
  const { TurnComposer } = await load(`${DIR}TurnComposer.tsx`, await modules())
  const worktree = a => {
    const h = mount(TurnComposer, { agent: a, blocked: '', startsChat: true, onUpdate: async () => {}, onSend: async () => {} })
    return all(h.tree, 'Checkbox').some(c => /Worktree/.test(text(c)))
  }
  assert.equal(worktree(agent()), true)
  assert.equal(worktree(agent({ project_id: null })), false, 'no repo, no worktree')
})

test('a failed turn says nothing was changed from the tools that turn had, not the agent’s', async () => {
  const { TurnFailure } = await load(`${DIR}TurnFailure.tsx`, await modules())
  const said = (agentTools, turnTools) => text(mount(TurnFailure, { agent: agent({ tools: agentTools }), steps: [], onRetry() {}, onRetryWith() {},
    turn: { id: 5, status: 'failed', error: 'boom', settings: { tools: turnTools } } }).tree)
  assert.match(said(['read', 'write'], ['read']), /can’t edit files/)
  assert.doesNotMatch(said(['read'], ['read', 'edit']), /can’t edit files/)
})

test('a workstream with no model yet opens on the project’s, and on no other', async () => {
  const opens = async (model, held) => {
    const saved = []
    const { TurnComposer } = await load(`${DIR}TurnComposer.tsx`, { ...(await modules()), './agentModels': await agentModels({ rows: ROWS, held, model }) })
    const h = mount(TurnComposer, { agent: agent({ template: 'workstream', provider: '', model: '' }), blocked: '',
      onUpdate: async p => { saved.push(p) }, onSend: async () => {} })
    await h.settle()
    return saved
  }
  assert.deepEqual(await opens('gpt-x', ['anthropic', 'openai']), [{ provider: 'openai', model: 'gpt-x', effort: '' }])
  assert.deepEqual(await opens('', ['anthropic', 'openai']), [], 'a project with no model: the person picks')
  assert.deepEqual(await opens('gpt-x', ['anthropic']), [], 'its provider is not connected: never another model in its place')
  const gateway = 'openrouter/moonshotai/kimi-x'
  assert.deepEqual(await opens(gateway, ['anthropic', 'openrouter']), [{ provider: 'openrouter', model: 'moonshotai/kimi-x', effort: '' }], 'a gateway’s model, which no list holds')
  assert.deepEqual(await opens('openai/gpt-new', ['openai']), [{ provider: 'openai', model: 'gpt-new', effort: '' }], 'a typed id')
  assert.deepEqual(await opens(gateway, ['anthropic']), [], 'the gateway is not connected: the person picks')
  assert.deepEqual(await opens('gone-model', ['anthropic', 'openai']), [], 'an id that names no provider: the person picks')
})
