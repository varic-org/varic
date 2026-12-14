// The agent create/edit flow is built from the design system only, and picks its model in THE
// shared model picker (R602). That picker takes a typed model id for a vendor provider — never
// for My model, where only a model that passed Test server runs (D2).
//
// Run: node --test apps/frontend/test/agents_design_system.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { all, load, mount, text, walk } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

const SRC = fileURLToPath(new URL('../src/', import.meta.url))
const DIR = `${SRC}pages/DevToolsPage/AgentsLocalTab/`
const PICKER = `${SRC}components/ModelPicker/`
const read = rel => readFileSync(join(SRC, rel), 'utf8')
const tsx = dir => readdirSync(dir).flatMap(f => statSync(join(dir, f)).isDirectory() ? tsx(join(dir, f))
  : f.endsWith('.tsx') ? [join(dir, f)] : [])

// A native control, a raw Chakra import, the native-<select> wrapper, or the ARIA a hand-rolled
// radio group / listbox needs. Each has a design-system twin: OptionSelect, SearchSelect,
// MultiSelect, ChoiceCards, HelpPopover. tabIndex={-1} stays allowed: it makes a heading a focus
// target after a view swap, never a tab stop.
const BANNED = [/<select\b/, /<input\b/, /<option\b/, /<button\b/, /<textarea\b/, /from '@chakra-ui/,
  /<Select[\s>]/, /role="radio(group)?"/, /tabIndex=(?!\{-1\})/, /aria-pressed=/]

test('every control in the agents tab comes from the design system', () => {
  const files = [...tsx(DIR), ...['HoldersRow.tsx', 'ConnectDialog.tsx', 'ConnectCards.tsx'].map(f => join(SRC, 'components/ConnectProvider', f))]
  const found = files.flatMap(f => BANNED.filter(re => re.test(readFileSync(f, 'utf8'))).map(re => `${f.slice(SRC.length)} ${re}`))
  assert.deepEqual(found, [])
})

test('the guard fires on a hand-rolled control', () => {
  for (const sample of ['<select value="">', '<Select size="sm">', 'role="radio"', "from '@chakra-ui/react'", 'aria-pressed={x}', 'tabIndex={i === at ? 0 : -1}'])
    assert.ok(BANNED.some(re => re.test(sample)), sample)
})

test('every agent model choice renders the one shared ModelPicker, and AgentModelPicker is gone', () => {
  assert.equal(existsSync(`${DIR}AgentModelPicker.tsx`), false)
  for (const rel of ['Inspector/ModelSection.tsx', 'TemplateGallery/SetupSheet.tsx', 'TurnComposer.tsx', 'TurnFailure.tsx']) {
    const src = read(`pages/DevToolsPage/AgentsLocalTab/${rel}`)
    assert.match(src, /import \{ ModelPicker \} from '(\.\.\/)+components\/ModelPicker'/, rel)
    assert.match(src, /<ModelPicker \{\.\.\./, rel)
    assert.doesNotMatch(src, /\bAgentModelPicker\b/, rel)
  }
})

const registry = await loadTs('../src/providers/registry.ts')
const typed = await loadTs('../src/components/ModelPicker/typedId.ts')
const row = (id, provider, extra = {}) => ({ id, name: id, provider, runtime: 'claude', capabilities: [], ...extra })

test('a typed id is non-empty, has no whitespace and a sensible length', () => {
  assert.equal(typed.typedIdError('gpt-5.7'), null)
  assert.equal(typed.typedIdError('  claude-opus-6  '), null)
  assert.match(typed.typedIdError(''), /Type/)
  assert.match(typed.typedIdError('gpt 5.7'), /spaces/)
  assert.match(typed.typedIdError('x'.repeat(typed.MODEL_ID_MAX + 1)), /at most/)
  assert.equal(typed.typedIdError('x'.repeat(typed.MODEL_ID_MAX)), null)
})

test('only vendor providers take a typed id: never My model, a gateway or an unusable one', () => {
  const models = [row('endpoint/qwen', 'endpoint'), row('gpt-5.6-luna', 'openai'), row('claude-x', 'anthropic'), row('or/x', 'openrouter')]
  assert.deepEqual(typed.typedProviders(models, () => true), ['anthropic', 'openai'])
  assert.deepEqual(typed.typedProviders(models, p => p !== 'openai'), ['anthropic'])
  assert.deepEqual(typed.typedProviders([row('endpoint/qwen', 'endpoint')], () => true), [])
  assert.ok(registry.providerDef('endpoint'))
})

const pickerModules = async () => ({
  '../../providers/registry': registry,
})
const { ModelPicker } = await load(`${PICKER}index.tsx`, await pickerModules())
const typedRow = tree => [...walk(tree)].find(n => n.type?.name === 'ModelRow' && /Use a model ID…/.test(text(n)))

test('the shared picker offers "Use a model ID…" for a vendor, and not for My model alone', () => {
  const vendor = mount(ModelPicker, { models: [row('claude-x', 'anthropic'), row('endpoint/q', 'endpoint')], value: { model: '' }, onChange() {} })
  assert.ok(typedRow(vendor.tree), 'offered beside a vendor')
  const mine = mount(ModelPicker, { models: [row('endpoint/q', 'endpoint')], value: { model: '' }, onChange() {} })
  assert.equal(typedRow(mine.tree), undefined, 'My model takes only a tested model')
})

test('a typed id shows as selected, marked typed, with its provider', () => {
  const h = mount(ModelPicker, { models: [row('gpt-5.6-luna', 'openai')], value: { model: 'gpt-5.7', provider: 'openai' }, onChange() {} })
  const trigger = [...walk(h.tree)].find(n => n.type?.name === 'Button' && /^Model: /.test(n.props['aria-label'] ?? ''))
  assert.match(trigger.props['aria-label'], /gpt-5\.7 · typed/)
  assert.match(text(typedRow(h.tree)), /gpt-5\.7 · typed/)
})

test('the typed-id pane emits the id with the provider the person chose, and refuses a bad id', async () => {
  const { TypedIdPane } = await load(`${PICKER}TypedIdPane.tsx`, await pickerModules())
  const used = []
  const h = mount(TypedIdPane, { providers: ['anthropic', 'openai'], initial: '', value: { model: '' }, onUse: (m, p) => used.push([m, p]) })
  const find = (type, re) => all(h.tree, type).find(n => re.test(n.props['aria-label'] ?? text(n)))
  assert.equal(find('SegmentedControl', /Provider/).props.value, '', 'no vendor preselected')
  find('Input', /Model ID/).props.onChange({ target: { value: 'gpt 5.7' } })
  h.flush()
  assert.match(text(h.tree), /no spaces/)
  find('Input', /Model ID/).props.onChange({ target: { value: 'gpt-5.7' } })
  h.flush()
  assert.equal(find('Button', /Use this ID/).props.disabled, true, 'no provider yet')
  find('SegmentedControl', /Provider/).props.onChange('openai')
  h.flush()
  assert.equal(find('Button', /Use this ID/).props.disabled, false)
  find('Button', /Use this ID/).props.onClick()
  assert.deepEqual(used, [['gpt-5.7', 'openai']])
})
