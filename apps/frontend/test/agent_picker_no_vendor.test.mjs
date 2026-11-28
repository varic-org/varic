// Run: node --test apps/frontend/test/agent_picker_no_vendor.test.mjs
// The agent's model picker is AI Chat's: the same catalog, the same held providers, the same key
// groups, for the same scope. On top an agent never selects a vendor nobody chose (R577), and in
// the cloud a sign-in does not count.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mount } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'
import { agentModels } from '../test-support/agent_picker.mjs'

globalThis.window ??= globalThis
const ROWS = [
  { id: 'claude-opus-4-8', name: 'Claude Opus 4.8', provider: 'anthropic', runtime: 'claude' },
  { id: 'gpt-5.6-luna', name: 'GPT-5.6 Luna', provider: 'openai', runtime: 'codex' },
  { id: 'endpoint/qwen', name: 'qwen', provider: 'endpoint', runtime: 'endpoint', capabilities: ['untested'] },
  { id: 'endpoint/llama', name: 'llama', provider: 'endpoint', runtime: 'endpoint' },
]

const mountPicker = async (opts, props) => {
  const { useAgentModelPicker } = await agentModels(opts)
  const picks = []
  const h = mount(p => useAgentModelPicker(p), { scope: { workspace_id: 1, box_id: null }, projectId: null, workspaceId: 1,
    value: { provider: '', model: '', effort: '' }, onChange: p => picks.push(p), ...props })
  await h.settle()
  return { h, picks }
}

test('the agent picker offers exactly what AI Chat offers for the same scope', async () => {
  const asked = []
  const sources = { anthropic: 'workspace', openai: 'team' }
  const { h } = await mountPicker({ rows: ROWS, held: ['anthropic'], sources, asked })
  const { toCatalogModels } = await loadTs('../src/components/modelCatalog.ts')
  const { withTeam, sourceLabels } = await loadTs('../src/utils/keyLookup.ts')
  const plain = rows => JSON.parse(JSON.stringify(rows))
  assert.deepEqual(plain(h.tree.models), plain(toCatalogModels(ROWS)), 'the chat catalog, Claude included')
  assert.deepEqual(h.tree.connectedProviders, withTeam(['anthropic'], sources))
  assert.deepEqual(h.tree.providerSources, sourceLabels(sources, 'Acme', true, { hosted: false, held: ['anthropic'] }))
  assert.deepEqual(asked, [[null, 1, true]], 'held providers asked as chat asks them, sign-ins counted here')
})

test('a cloud agent does not count a sign-in', async () => {
  const asked = []
  await mountPicker({ rows: ROWS, cloud: true, asked })
  assert.deepEqual(asked, [[null, 1, false]])
})

test('an agent with no provider is not given the first one listed', async () => {
  const { h, picks } = await mountPicker({ rows: ROWS, held: ['anthropic'] })
  assert.deepEqual(picks, [])
  h.tree.onChange({ model: '' })
  assert.deepEqual(picks, [{ provider: '', model: '', effort: '' }], 'Provider default names no vendor')
})

test('a chosen Pi provider with no model gets its first model that passed Test server', async () => {
  const { picks } = await mountPicker({ rows: ROWS }, { value: { provider: 'endpoint', model: '', effort: '' } })
  assert.deepEqual(picks, [{ provider: 'endpoint', model: 'llama', effort: '' }])
})

test('picking a model picks its provider; a server model is stored by its own name', async () => {
  const { h, picks } = await mountPicker({ rows: ROWS }, { value: { provider: 'endpoint', model: 'llama', effort: '' } })
  assert.equal(h.tree.value.model, 'endpoint/llama')
  h.tree.onChange({ model: 'claude-opus-4-8', effort: 'high' })
  assert.deepEqual(picks.at(-1), { provider: 'anthropic', model: 'claude-opus-4-8', effort: 'high' })
})

test('a server model Test server saw think offers Pi thinking levels; the rest offer none', async () => {
  const rows = [...ROWS, { id: 'endpoint/qwen3.5', name: 'qwen3.5', provider: 'endpoint', runtime: 'endpoint', capabilities: ['thinks'] }]
  const { h } = await mountPicker({ rows })
  const by = Object.fromEntries(h.tree.models.map(m => [m.id, m]))
  assert.deepEqual(by['endpoint/qwen3.5'].reasoning_levels, ['off', 'low', 'medium', 'high'])
  assert.equal(by['endpoint/qwen3.5'].default_reasoning_level, 'medium', 'what the model does when nothing is sent')
  assert.deepEqual(by['endpoint/llama'].reasoning_levels ?? [], [])
})
