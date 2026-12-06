// Run: node --test apps/frontend/test/typed_model_ids.test.mjs
// A typed model id ("Use a model ID…") is stored with its vendor (R602): chat, workflow steps and
// harness roles get `<provider>/<id>`, an agent its own `provider` column and the vendor's id. The
// prefix is a catalog vendor or a reserved namespace (a gateway's `openrouter/<vendor>/<model>`),
// never My model or a stranger; only a catalog vendor is offered in "Use a model ID…".
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { all, load, mount, walk } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'
import { agentModels } from '../test-support/agent_picker.mjs'

globalThis.window ??= globalThis
const SRC = fileURLToPath(new URL('../src/', import.meta.url))
const registry = await loadTs('../src/providers/registry.ts')
const typed = await loadTs('../src/components/ModelPicker/typedId.ts')
// One table of id -> what it names, read by the backend's and the runner's suites too.
const { cases } = JSON.parse(readFileSync(new URL('../../../services/model_id_cases.json', import.meta.url), 'utf8'))
const row = (id, provider) => ({ id, name: id, provider, runtime: 'codex', capabilities: [] })

test('a typed id is namespaced by its vendor, and only a vendor is a prefix', () => {
  assert.equal(typed.typedModelId('openai', 'gpt-5.7'), 'openai/gpt-5.7')
  assert.deepEqual(typed.splitTyped('google/gemini-9/pro'), { provider: 'google', id: 'gemini-9/pro' })
  for (const not of ['endpoint/qwen', 'meta/llama', 'gpt-5.7', 'openai/', '/x'])
    assert.equal(typed.splitTyped(not), null, not)
})

test('every plane reads a stored id the same way', () => {
  for (const c of cases) {
    assert.deepEqual(typed.splitTyped(c.id), c.typed ? { provider: c.provider, id: c.model } : null, c.id)
    if (c.typed) assert.equal(typed.typedIdError(c.model, c.provider) === null, c.storable, c.id)
  }
})

test('the prefixes are the catalog’s, and "Use a model ID…" never offers a namespace', () => {
  const catalog = JSON.parse(readFileSync(new URL('../../../services/model_catalog.json', import.meta.url), 'utf8'))
  assert.deepEqual(registry.TYPED_VENDORS, [...new Set(catalog.models.map(m => m.provider))])
  assert.deepEqual(registry.ID_NAMESPACES, catalog.namespaces.map(n => n.provider))
  assert.ok(registry.ID_NAMESPACES.every(n => registry.providerDef(n) && !registry.TYPED_VENDORS.includes(n)))
  const rows = [row('gpt-5.6-luna', 'openai'), row('openrouter/anthropic/claude-x', 'openrouter')]
  assert.deepEqual(typed.typedProviders(rows, () => true), ['openai'])
})

test('the stored form, vendor included, fits the shortest store', () => {
  assert.equal(typed.typedIdError('x'.repeat(typed.MODEL_ID_MAX - 7), 'openai'), null)
  assert.match(typed.typedIdError('x'.repeat(typed.MODEL_ID_MAX - 6), 'openai'), /at most 93/)
})

const { ModelPicker } = await load(`${SRC}components/ModelPicker/index.tsx`, { '../../providers/registry': registry })

test('the picker shows a stored typed id bare, typed, from its vendor, and emits the namespaced form', () => {
  const changes = []
  const h = mount(ModelPicker, { models: [row('gpt-5.6-luna', 'openai')], value: { model: 'openai/gpt-5.7' },
    onChange: v => changes.push(v) })
  const trigger = [...walk(h.tree)].find(n => n.type?.name === 'Button' && /^Model: /.test(n.props['aria-label'] ?? ''))
  assert.match(trigger.props['aria-label'], /Model: gpt-5\.7 · typed from OpenAI/)
  trigger.props.onClick?.()
  h.flush()
  const pane = all(h.tree, 'TypedIdPane')[0]
  assert.ok(pane, 'the typed pane is the one shown')
  pane.props.onUse('gpt-5.8', 'openai')
  assert.deepEqual(changes, [{ model: 'openai/gpt-5.8', provider: 'openai' }])
})

test('an agent keeps the vendor in its provider and the vendor’s own id as its model', async () => {
  const { useAgentModelPicker } = await agentModels({ rows: [{ id: 'gpt-5.6-luna', name: 'Luna', provider: 'openai' },
    { id: 'endpoint/qwen', name: 'qwen', provider: 'endpoint' }] })
  const picks = []
  const h = mount(p => useAgentModelPicker(p), { scope: { kind: 'workspace', workspaceId: 9 }, projectId: null, workspaceId: 9,
    value: { provider: 'openai', model: 'gpt-5.6-luna', effort: '' }, onChange: p => picks.push(p) })
  await h.settle()
  h.tree.onChange({ model: 'openai/gpt-5.7', provider: 'openai' })
  h.tree.onChange({ model: 'openrouter/anthropic/claude-x', provider: 'openrouter' })
  h.tree.onChange({ model: 'endpoint/qwen' })
  assert.deepEqual(picks, [{ provider: 'openai', model: 'gpt-5.7', effort: '' },
    { provider: 'openrouter', model: 'anthropic/claude-x', effort: '' }, { provider: 'endpoint', model: 'qwen', effort: '' }])
})

test('the typed pane prefills only an id that was typed, never a namespace id’s tail on another vendor', async () => {
  const { TypedIdPane } = await load(`${SRC}components/ModelPicker/TypedIdPane.tsx`, { '../../providers/registry': registry })
  const pane = model => {
    const h = mount(TypedIdPane, { providers: ['anthropic', 'openai'], initial: '', value: { model }, onUse() {} })
    return [all(h.tree, 'SegmentedControl')[0].props.value, all(h.tree, 'Input')[0].props.value]
  }
  assert.deepEqual(pane('openai/gpt-5.7'), ['openai', 'gpt-5.7'])
  assert.deepEqual(pane('openrouter/anthropic/claude-x'), ['', ''])
  assert.equal(typed.typedPick('openrouter/anthropic/claude-x'), null)
})

test('a saved id no provider offers anymore reads "No longer available", never typed, and says why', () => {
  for (const model of ['endpoint/mine-model-x', 'retired-model']) {
    const h = mount(ModelPicker, { models: [row('gpt-5.6-luna', 'openai')], value: { model }, onChange() {} })
    const trigger = [...walk(h.tree)].find(n => n.type?.name === 'Button' && /^Model: /.test(n.props['aria-label'] ?? ''))
    assert.equal(trigger.props['aria-label'], `Model: No longer available · ${model.slice(model.lastIndexOf('/') + 1)}`, model)
    assert.ok(all(h.tree, 'ProviderDot').some(d => d.props.color === 'warning.solid'), 'a warning dot')
    trigger.props.onClick?.()
    const open = h.flush()
    assert.equal(all(open, 'TypedIdPane').length, 0, 'not offered as typed')
    assert.ok(all(open, 'Text', /isn’t offered by any connected provider anymore\. Pick another\./).length, 'the detail says why')
  }
  // A gateway's id is never called gone: any exact id may be typed, so one its list dropped
  // reads like any other and fails when it runs, with the gateway's own error.
  const h = mount(ModelPicker, { models: [row('gpt-5.6-luna', 'openai')], value: { model: 'openrouter/anthropic/claude-x' }, onChange() {} })
  const label = [...walk(h.tree)].find(n => n.type?.name === 'Button' && /^Model: /.test(n.props['aria-label'] ?? '')).props['aria-label']
  assert.equal(label, 'Model: claude-x · via OpenRouter')
})

test('nothing armed: the trigger says "Choose a model", muted, no dot; nothing connected: "Connect an AI provider" and its click connects', async () => {
  const trig = tree => [...walk(tree)].find(n => n.type?.name === 'Button' && /^Model: /.test(n.props['aria-label'] ?? ''))
  const h = mount(ModelPicker, { models: [row('gpt-5.6-luna', 'openai')], value: { model: '' }, onChange() {}, connectedProviders: ['openai'] })
  assert.equal(trig(h.tree).props['aria-label'], 'Model: Choose a model')
  assert.equal(all(trig(h.tree), 'ProviderDot').length, 0, 'no colour dot')
  assert.ok(all(trig(h.tree), 'Text', /^Choose a model$/).some(t => t.props.color === 'fg.muted'))
  const asked = []
  const none = mount(ModelPicker, { models: [row('gpt-5.6-luna', 'openai')], value: { model: '' }, onChange() {}, connectedProviders: [],
    connect: { connect: async () => true, canConnect: () => true, connectAny: async () => { asked.push('any') } } })
  assert.equal(trig(none.tree).props['aria-label'], 'Model: Connect an AI provider')
  const pop = all(none.tree, 'Popover')[0]
  pop.props.onOpenChange({ open: true })
  await new Promise(r => setTimeout(r, 5))
  assert.deepEqual(asked, ['any'], 'the click opens the connect flow')
  assert.equal(all(none.flush(), 'Popover')[0].props.open, false, 'not an empty menu')
})
