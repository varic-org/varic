// Run: node --test apps/frontend/test/model_picker_gateway_typing.test.mjs
// What a gateway's pane does with what is typed: which model comes first, when the text can be
// used as typed, and what a pasted stored id (`<gateway>/<vendor>/<model>`) means.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, load, mount, text } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

globalThis.window ??= globalThis
const PICKER = fileURLToPath(new URL('../src/components/ModelPicker/', import.meta.url))
const R = await loadTs('../src/providers/registry.ts')
const GW = R.REGISTRY.find(p => p.live_models)
const NAME = GW.label
const gateway = await load(`${PICKER}gateway.ts`, { '../../providers/registry': R })
const { GatewayPane } = await load(`${PICKER}GatewayPane.tsx`, { '../../providers/registry': R })

const M = (id, name) => ({ id, name, vendor: id.split('/')[0], context: 128_000, price_in: 1, price_out: 2, free: false })
// The server's order (newest first), as a search for `gpt-4o` met it: the plain id sixth.
const LIST = [
  M('openai/gpt-4o-mini-search-preview', 'OpenAI: GPT-4o-mini Search Preview'),
  M('openai/gpt-4o-search-preview', 'OpenAI: GPT-4o Search Preview'),
  M('openai/chatgpt-4o-latest', 'OpenAI: ChatGPT-4o'),
  M('openai/gpt-4o-2024-11-20', 'OpenAI: GPT-4o (2024-11-20)'),
  M('openai/gpt-4o-mini', 'OpenAI: GPT-4o-mini'),
  M('openai/gpt-4o', 'OpenAI: GPT-4o'),
  M('gpt-4o-labs/tuned', 'Labs: Tuned'),
  M('acme/other', 'Acme: gpt-4o distilled'),
]
const ids = q => gateway.rankMatches(LIST, q).map(m => m.id)

test('the exact id comes first, with or without its vendor; then the model’s own start, the id’s, a part of it, the name', () => {
  assert.deepEqual(ids('gpt-4o'), [
    'openai/gpt-4o',
    'openai/gpt-4o-mini-search-preview', 'openai/gpt-4o-search-preview', 'openai/gpt-4o-2024-11-20', 'openai/gpt-4o-mini',
    'gpt-4o-labs/tuned',
    'openai/chatgpt-4o-latest',
    'acme/other',
  ])
  assert.equal(ids('openai/gpt-4o')[0], 'openai/gpt-4o')
  assert.equal(ids('OPENAI/GPT-4O-MINI')[0], 'openai/gpt-4o-mini', 'case aside')
  assert.deepEqual(ids('openai').slice(0, 2), ['openai/gpt-4o-mini-search-preview', 'openai/gpt-4o-search-preview'], 'one rank keeps the server’s order')
})

test('a stored id typed whole is the gateway’s own id: its one prefix comes off, and no more', () => {
  const own = (t, list = LIST) => gateway.ownId(GW.id, t, list)
  assert.equal(own(`${GW.id}/openai/gpt-4o-mini`), 'openai/gpt-4o-mini')
  assert.equal(own(` ${GW.id}/acme-labs/brand-new-1 `), 'acme-labs/brand-new-1')
  assert.equal(own('openai/gpt-4o-mini'), 'openai/gpt-4o-mini')
  assert.equal(own('acme/group/model-x'), 'acme/group/model-x', 'three parts of another vendor’s stay')
  assert.equal(own(`${GW.id}/auto`), `${GW.id}/auto`, 'the gateway’s own two-part id is not a stored one')
  assert.equal(own(`${GW.id}/a/b`, [M(`${GW.id}/a/b`, 'Listed')]), `${GW.id}/a/b`, 'an id the list holds is itself')
  assert.equal(own('gpt 4o'), 'gpt 4o')
})

const row = { key: `g:${GW.id}`, provider: GW.id, state: 'ok', reason: '', text: NAME, carries: false, selected: false }
const pane = (typed, { listing = { models: LIST, source: 'live', fetched_at: 'now' }, picked = [] } = {}) => mount(GatewayPane, {
  row, data: { listing, used: [], key: null, workspace: 'Acme' }, text: typed, setText() {}, selectedId: '',
  onPick: id => picked.push(id), connectBlocked: null, onConnect() {}, onShow() {}, inputRef: { current: null }, baseId: 'b' })
const options = h => all(h.tree, 'Box').filter(b => b.props.role === 'option').map(o => text(o))

test('"Use as typed" is offered under the matches for an exact id the list does not hold, however many it is a part of', () => {
  // The list leaves out models with no tool support: an id it lacks can be a part of ones it has.
  const h = pane('openai/gpt-4o-min')
  const shown = options(h)
  assert.equal(shown.length, 3)
  assert.match(shown[0], /^openai\/gpt-4o-mini-search-preview/)
  assert.match(shown.at(-1), /^Use as typed:openai\/gpt-4o-min/)
  assert.doesNotMatch(text(h.tree), /No .* model matches/)
  // The id the list holds is that row, never a second one to use as typed.
  assert.ok(!options(pane('openai/gpt-4o')).some(o => /Use as typed/.test(o)))
  assert.ok(!options(pane('gpt-4o')).some(o => /Use as typed/.test(o)), 'a name is no id')
})

test('a stored id typed whole finds the model it names, and is used as that model', () => {
  const picked = []
  const h = pane(`${GW.id}/openai/gpt-4o-mini`, { picked })
  assert.match(options(h)[0], /^openai\/gpt-4o-mini128k/)
  all(h.tree, 'Input')[0].props.onKeyDown({ key: 'Enter', preventDefault() {} })
  const unknown = pane(`${GW.id}/acme-labs/brand-new-1`, { picked })
  assert.deepEqual(options(unknown).map(o => o.replace(/A wrong ID.*/, '')), ['Use as typed:acme-labs/brand-new-1'])
  all(unknown.tree, 'Input')[0].props.onKeyDown({ key: 'Enter', preventDefault() {} })
  assert.deepEqual(picked, ['openai/gpt-4o-mini', 'acme-labs/brand-new-1'], 'never with the gateway’s name twice')
})

test('while the list is still being read an exact id is usable with Enter; a name waits', () => {
  const picked = []
  const h = pane('acme-labs/brand-new-1', { listing: undefined, picked })
  assert.match(options(h)[0], /^Use as typed:acme-labs\/brand-new-1/)
  all(h.tree, 'Input')[0].props.onKeyDown({ key: 'Enter', preventDefault() {} })
  assert.deepEqual(picked, ['acme-labs/brand-new-1'])
  assert.deepEqual(options(pane('llama', { listing: undefined })), [])
})

test('the field is a combobox over a listbox, and says so', () => {
  const input = all(pane('gpt').tree, 'Input')[0]
  assert.equal(input.props.role, 'combobox')
  assert.equal(input.props['aria-haspopup'], 'listbox')
})

test('the pane links to where the gateway lists its models, from the registry, never a literal address', async () => {
  const { readFileSync } = await import('node:fs')
  const pane = readFileSync(new URL('../src/components/ModelPicker/GatewayPane.tsx', import.meta.url), 'utf8')
  assert.match(pane, /const page = providerDef\(provider\)\?\.models_page/)
  assert.match(pane, /<Link href=\{page\} target="_blank" rel="noreferrer"/)
  assert.doesNotMatch(pane, /openrouter\.ai/)
  const gen = readFileSync(new URL('../src/providers/registry_gen.ts', import.meta.url), 'utf8')
  assert.match(gen, /"models_page": "https:\/\/openrouter\.ai\/models"/)
})
