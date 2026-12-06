// Run: node --test apps/frontend/test/model_picker_gateway.test.mjs
// A GATEWAY in the one model picker: a provider whose models are typed and looked up live (the
// registry's `live_models`) is ONE row, and its pane takes a model name or id. Nothing of it
// shows while a provider is hidden (none is today: the mechanism, on a copy switched off).
import { beforeEach, test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, load, mount, text, walk } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

globalThis.window ??= globalThis
globalThis.requestAnimationFrame ??= fn => setTimeout(fn, 0)
globalThis.document ??= { getElementById: () => null }
const SRC = fileURLToPath(new URL('../src/', import.meta.url))
const PICKER = `${SRC}components/ModelPicker/`

// The registry as it ships, the gateway shown -- and a copy of its own with it hidden.
const shown = await loadTs('../src/providers/registry.ts')
const GW = shown.REGISTRY.find(p => p.live_models)
assert.equal(GW.hidden, false, 'the gateway ships shown')
const hidden = await loadTs('../src/providers/registry.ts')
hidden.REGISTRY.find(p => p.live_models).hidden = true
const NAME = GW.label

const M = (id, name, context, price_in, price_out) =>
  ({ id, name, vendor: id.split('/')[0], context, price_in, price_out, free: id.endsWith(':free') || (price_in === 0 && price_out === 0) })
const LIST = [
  M('meta-llama/llama-4-maverick', 'Meta: Llama 4 Maverick', 1_000_000, 0.2, 0.8),
  M('anthropic/claude-sonnet-4.5', 'Anthropic: Claude Sonnet 4.5', 200_000, 3, 15),
  M('meta-llama/llama-3.3-70b-instruct:free', 'Meta: Llama 3.3 70B Instruct (free)', 128_000, 0, 0),
  M('nousresearch/hermes-5-llama-4-405b', 'Nous: Hermes 5 Llama 4', 128_000, 0.8, 0.8),
  M('openrouter/auto', 'Auto Router', 2_000_000, null, null),
  ...[1, 2, 3, 4, 5, 6].map(n => M(`qwen/qwen3.8-coder-${n}`, `Qwen: Qwen3.8 Coder ${n}`, 256_000, 0.4, 1.6)),
]

const gateway = await load(`${PICKER}gateway.ts`, { '../../providers/registry': shown })
const gatewayHidden = await load(`${PICKER}gateway.ts`, { '../../providers/registry': hidden })

test('matches: every word in the id, name or vendor; the id itself first, then a prefix, newest first within each', () => {
  const ids = q => gateway.rankMatches(LIST, q).map(m => m.id)
  assert.deepEqual(ids('llama'), ['meta-llama/llama-4-maverick', 'meta-llama/llama-3.3-70b-instruct:free', 'nousresearch/hermes-5-llama-4-405b'])
  assert.deepEqual(ids('nous llama'), ['nousresearch/hermes-5-llama-4-405b'])
  assert.deepEqual(ids('ANTHROPIC'), ['anthropic/claude-sonnet-4.5'], 'the vendor finds it, case aside')
  assert.equal(ids('qwen/qwen3.8-coder-4')[0], 'qwen/qwen3.8-coder-4', 'the exact id is first')
  assert.equal(ids('qwen').length, 6)
  assert.deepEqual(ids('   '), [])
  assert.deepEqual(ids('no-such-model'), [])
})

test('an exact id is the catalog’s `vendor/model`, never a looser rule of the picker’s own', () => {
  for (const ok of ['acme-labs/brand-new-1', 'meta-llama/llama-3.3-70b-instruct:free', 'anthropic/claude-sonnet-4.5', ' x/y '])
    assert.equal(gateway.isExactId(GW.id, ok), true, ok)
  for (const not of ['llama', 'acme/', '/x', 'two words/x', '', `v/${'x'.repeat(100)}`])
    assert.equal(gateway.isExactId(GW.id, not), false, not)
})

test('context, price and Free read short; an unknown price shows none', () => {
  assert.equal(gateway.contextShort(128_000), '128k')
  assert.equal(gateway.contextShort(1_000_000), '1M')
  assert.equal(gateway.contextShort(1_050_000), '1.05M')
  assert.equal(gateway.contextShort(null), '')
  assert.equal(gateway.priceShort(M('a/b', 'B', 1, 0.6, 2.2)), '$0.6 / $2.2')
  assert.equal(gateway.priceShort(M('a/b', 'B', 1, 0.075, 15)), '$0.075 / $15')
  assert.equal(gateway.priceShort(M('a/b:free', 'B', 1, 0, 0)), 'Free')
  assert.equal(gateway.priceShort(M('a/b', 'B', 1, null, null)), '')
  assert.equal(gateway.metaLine(LIST[0]), '1M · $0.2 / $0.8')
  assert.equal(gateway.metaLine(LIST[4]), '2M', 'no price, no separator')
})

test('a stored id is the gateway’s name and the model’s own id, and back -- `:free` and a vendor’s name included', () => {
  for (const id of ['anthropic/claude-sonnet-4.5', 'meta-llama/llama-3.3-70b-instruct:free', 'openrouter/auto']) {
    const stored = gateway.storedId(GW.id, id)
    assert.equal(stored, `${GW.id}/${id}`)
    assert.deepEqual(gateway.gatewayPick({ model: stored }), { provider: GW.id, id }, stored)
    // An agent keeps the two apart: its provider, and the gateway's own id as its model.
    assert.deepEqual(gateway.gatewayPick({ model: id, provider: GW.id }), { provider: GW.id, id }, id)
    assert.deepEqual(gateway.gatewayPick({ model: stored, provider: GW.id }), { provider: GW.id, id }, 'a pick echoed back')
  }
  assert.equal(gateway.gatewayPick({ model: 'anthropic/claude-x' }), null, 'a vendor’s typed id is direct')
  assert.equal(gateway.gatewayPick({ model: 'gpt-6-luna', provider: 'openai' }), null)
  assert.equal(gateway.gatewayLabel(GW.id, 'meta-llama/llama-3.3-70b-instruct:free'), `llama-3.3-70b-instruct:free · via ${NAME}`)
  assert.equal(gatewayHidden.gatewayPick({ model: `${GW.id}/anthropic/claude-x` }), null, 'hidden: no gateway')
  assert.deepEqual(gatewayHidden.gatewayProviders(), [])
})

test('the row is usable on the answers every vendor’s rows are gated on, plus its key refused', () => {
  const on = (o = {}) => gateway.gatewayState(GW.id, { connected: true, ...o }).state
  assert.equal(on(), 'ok')
  assert.equal(on({ connected: false }), 'none')
  assert.equal(on({ key: { whose: 'team', tail: 'sk-or-…abcd', refused: true } }), 'bad')
  assert.equal(on({ runnableRuntimes: ['claude', 'pi'] }), 'off', 'the surface’s roster names a gateway by its id, never its engine')
  assert.equal(on({ runnableRuntimes: ['claude', GW.id] }), 'ok')
  assert.equal(on({ blocked: 'Back online to use team keys' }), 'off')
  assert.equal(gateway.keyTail({ whose: 'team', tail: 'sk-or-…abcd', refused: false }), '··abcd')
  assert.equal(gateway.keyTail({ whose: 'team', tail: null, refused: false }), '')
  assert.equal(gateway.keyWords({ whose: 'mine' }, 'Acme'), 'your own key')
  assert.equal(gateway.keyWords({ whose: 'team' }, 'Acme'), 'Acme’s key')
  assert.equal(gateway.keyWords({ whose: 'project' }, 'Acme'), 'this project’s key')
})

// ---- the picker ----
const row = (id, provider) => ({ id, name: id, provider, runtime: 'codex', capabilities: [] })
const MODELS = [row('gpt-6-luna', 'openai')]
const calls = []
let KEY = { whose: 'team', tail: 'sk-or-…k4Tz', refused: false }
// The desktop app: the hosted workspace whose team key this computer spends (null on the web).
let TEAM_WS = null
let LISTING = { models: LIST, source: 'live', fetched_at: 'now' }
const api = { providersService: {
  list: async scope => { calls.push(['list', scope]); return { scope: 'team', team_workspace: TEAM_WS, providers: [{ id: GW.id, label: NAME, methods: ['api_key'], connected: true, key: KEY }] } },
  used: async (p, scope) => { calls.push(['used', p, scope]); return [{ id: 'anthropic/claude-sonnet-4.5', last_used_at: 'now' }] },
  models: async p => { calls.push(['models', p]); return LISTING },
} }
const workspaces = { devtoolsService: { listWorkspaces: async () => [{ id: 3, name: 'Acme', status: 'active', is_active: true }] } }
// Whose key pays is read once per scope and kept a few seconds: each test here is its own moment.
const reads = await load(`${PICKER}gatewayReads.ts`, { '../../services/providersService': api })
beforeEach(() => reads.forgetProviders())
const MODS = { './gatewayReads': reads, '../../services/providersService': api, '../../services/devtoolsService': workspaces,
  '../../utils/activeWorkspace': await loadTs('../src/utils/activeWorkspace.ts') }
const { ModelPicker } = await load(`${PICKER}index.tsx`, { '../../providers/registry': shown, ...MODS })
const { ModelPicker: HiddenPicker } = await load(`${PICKER}index.tsx`, { '../../providers/registry': hidden, ...MODS })
const { GatewayPane } = await load(`${PICKER}GatewayPane.tsx`, { '../../providers/registry': shown })

const trigger = tree => [...walk(tree)].find(n => n.type?.name === 'Button' && /^Model: /.test(n.props['aria-label'] ?? ''))
const options = tree => all(tree, 'ModelRow')
const gwRow = tree => options(tree).find(r => r.props.id.includes('-row-g:'))
const paneOf = tree => all(tree, 'GatewayPane')[0]
const open = async h => { all(h.tree, 'Popover')[0].props.onOpenChange({ open: true }); return h.settle() }
const picker = (props = {}, Picker = ModelPicker) => mount(Picker, { models: MODELS, value: { model: '' }, onChange() {},
  connectedProviders: ['openai', GW.id], scope: { workspaceId: 3 }, ...props })
/** The pane as it draws for the picker's state: its own element, rendered. */
const drawn = (tree, over = {}) => { const p = paneOf(tree); return mount(GatewayPane, { ...p.props, ...over }) }

test('shown: one row for the gateway under no model list; hidden: nothing of it, and a stored id is no longer available', async () => {
  const h = picker()
  await open(h)
  assert.equal(options(h.tree).filter(r => r.props.id.includes('-row-g:')).length, 1)
  assert.equal(text(gwRow(h.tree)).replace('›', ''), NAME)
  assert.equal(all(h.tree, 'Text', new RegExp(`^${GW.vendor}$`)).filter(t => t.props.textStyle === 'label').length, 0, 'no group of models')

  const off = picker({ value: { model: `${GW.id}/anthropic/claude-x` } }, HiddenPicker)
  await open(off)
  assert.equal(gwRow(off.tree), undefined)
  assert.equal(paneOf(off.tree), undefined)
  assert.equal(trigger(off.tree).props['aria-label'], 'Model: No longer available · claude-x')
})

test('a model on the gateway reads `model · via <gateway>` on the closed button, its row ticked with the id under it', async () => {
  const h = picker({ value: { model: `${GW.id}/meta-llama/llama-3.3-70b-instruct:free` } })
  await h.settle()
  const t = trigger(h.tree)
  assert.equal(t.props['aria-label'], `Model: llama-3.3-70b-instruct:free · via ${NAME}`)
  assert.equal(t.props.title, 'meta-llama/llama-3.3-70b-instruct:free', 'the whole id on hover')
  assert.ok(all(t, 'ProviderDot').some(d => d.props.color === GW.dot), 'the gateway’s own dot')
  assert.ok(!/No longer available|typed/.test(text(t)))
  await open(h)
  const r = gwRow(h.tree)
  assert.equal(r.props.selected, true)
  assert.match(text(r), /✓/)
  assert.match(text(r), /meta-llama\/llama-3\.3-70b-instruct:free/)
  assert.equal(paneOf(h.tree).props.selectedId, 'meta-llama/llama-3.3-70b-instruct:free', 'it opens on its own pane')
  assert.equal(all(h.tree, 'TypedIdPane').length, 0)
})

test('an agent’s pair (its provider, the gateway’s own id) is the same pick, and a pick goes back as the pair’s parts', async () => {
  const changes = []
  const h = picker({ value: { model: 'anthropic/claude-sonnet-4.5', provider: GW.id }, onChange: v => changes.push(v) })
  await h.settle()
  assert.equal(trigger(h.tree).props['aria-label'], `Model: claude-sonnet-4.5 · via ${NAME}`)
  paneOf(h.tree).props.onPick('meta-llama/llama-4-maverick')
  assert.deepEqual(changes, [{ model: `${GW.id}/meta-llama/llama-4-maverick`, provider: GW.id }], 'no effort, no thinking')
  // The agents' boundary (`agentModels.ts`) splits exactly that into provider + the gateway's id.
  const { agentModels } = await import('../test-support/agent_picker.mjs')
  const { useAgentModelPicker } = await agentModels({ rows: [{ id: 'gpt-6-luna', name: 'Luna', provider: 'openai' }] })
  const picks = []
  const a = mount(p => useAgentModelPicker(p), { scope: { kind: 'workspace', workspaceId: 9 }, projectId: null, workspaceId: 9,
    value: { provider: GW.id, model: 'anthropic/claude-sonnet-4.5', effort: '' }, onChange: p => picks.push(p) })
  await a.settle()
  assert.deepEqual(a.tree.value, { model: 'anthropic/claude-sonnet-4.5', provider: GW.id })
  assert.deepEqual(a.tree.scope, { workspaceId: 9 })
  a.tree.onChange(changes[0])
  assert.deepEqual(picks, [{ provider: GW.id, model: 'meta-llama/llama-4-maverick', effort: '' }])
})

test('the pane: who bills it and on whose key, then what the workspace used before, read for the picker’s scope', async () => {
  calls.length = 0
  const h = picker({ scope: { projectId: 7 } })
  assert.deepEqual(calls, [], 'nothing is read while the picker is closed on another model')
  await open(h)
  gwRow(h.tree).props.onHover()
  await h.settle()
  assert.deepEqual(calls.filter(c => c[0] !== 'models'), [['list', { projectId: 7 }], ['used', GW.id, { projectId: 7 }]])
  const p = drawn(h.tree)
  assert.match(text(p.tree), new RegExp(`Billed by ${NAME}, on Acme’s key ··k4Tz`))
  assert.match(text(p.tree), /Used before/)
  assert.match(text(p.tree), /Models anyone in Acme has used\./)
  const used = all(p.tree, 'Box').filter(b => b.props.role === 'option')
  assert.deepEqual(used.map(o => text(o)), ['anthropic/claude-sonnet-4.5'], 'its price waits for the list')
  const input = all(p.tree, 'Input')[0]
  assert.equal(input.props.placeholder, 'Type a model name or ID')
  assert.equal(input.props.role, 'combobox')
  assert.equal(input.props['aria-controls'], all(p.tree, 'VStack').find(v => v.props.role === 'listbox').props.id)
  assert.equal(input.props['aria-activedescendant'], used[0].props.id)
})

test('in the desktop app the pane names the TEAM’s workspace for its key, and says the used list is this computer’s', async () => {
  // This computer's own record of the workspace is "Acme" (`listWorkspaces`); the team is "test".
  TEAM_WS = { id: 1, name: 'test' }
  const was = KEY
  KEY = { whose: 'team', tail: null, refused: false }
  const h = picker()
  await open(h)
  gwRow(h.tree).props.onHover()
  await h.settle()
  const words = text(drawn(h.tree).tree)
  assert.match(words, new RegExp(`Billed by ${NAME}, on test’s key`))
  assert.match(words, /Models used on this computer in test\./)
  assert.doesNotMatch(words, /Acme/)
  // My own key there: "your own key", and the list is still this computer's, in the team's workspace.
  KEY = { whose: 'mine', tail: 'sk-or-…k4Tz', refused: false }
  reads.forgetProviders()
  const mine = picker()
  await open(mine)
  gwRow(mine.tree).props.onHover()
  await mine.settle()
  assert.match(text(drawn(mine.tree).tree), new RegExp(`Billed by ${NAME}, on your own key ··k4Tz`))
  assert.match(text(drawn(mine.tree).tree), /Models used on this computer in test\./)
  const none = text(drawn(mine.tree, { data: { ...paneOf(mine.tree).props.data, used: [] } }).tree)
  assert.match(none, /Models used on this computer in test are remembered here, so next time you just pick\./)
  KEY = was
  TEAM_WS = null
})

test('typing lists up to six matches with context and price, says how many more, and Enter takes the first', async () => {
  const picked = []
  const h = picker()
  await open(h)
  gwRow(h.tree).props.onHover()
  h.flush()
  paneOf(h.tree).props.onShow()
  paneOf(h.tree).props.onShow()
  await h.settle()
  assert.equal(calls.filter(c => c[0] === 'models').length >= 1, true)
  const p = drawn(h.tree, { text: 'qwen', onPick: id => picked.push(id) })
  const rows = all(p.tree, 'Box').filter(b => b.props.role === 'option')
  assert.equal(rows.length, 6)
  assert.match(text(rows[0]), /qwen\/qwen3\.8-coder-1.*256k · \$0\.4 \/ \$1\.6/)
  const llama = drawn(h.tree, { text: 'llama', onPick: id => picked.push(id) })
  assert.match(text(llama.tree), /llama-3\.3-70b-instructFree128k · Free/, 'Free is a tag, never cut with the id')
  assert.doesNotMatch(text(llama.tree), /more\. Keep typing/)
  const many = drawn(h.tree, { text: 'e', onPick: id => picked.push(id) })
  assert.match(text(many.tree), /5 more\. Keep typing to narrow\./)
  const key = k => all(llama.tree, 'Input')[0].props.onKeyDown({ key: k, preventDefault() {} })
  key('Enter')
  key('ArrowDown'); llama.flush()
  key('Enter')
  assert.deepEqual(picked, ['meta-llama/llama-4-maverick', 'meta-llama/llama-3.3-70b-instruct:free'])
})

test('one list read for the picker’s lifetime, whatever is typed', async () => {
  calls.length = 0
  const h = picker()
  await open(h)
  gwRow(h.tree).props.onHover(); h.flush()
  for (let i = 0; i < 3; i++) paneOf(h.tree).props.onShow()
  await h.settle()
  paneOf(h.tree).props.setText('llama'); await h.settle()
  paneOf(h.tree).props.onShow()
  assert.equal(calls.filter(c => c[0] === 'models').length, 1)
})

/** The gateway's pane kept mounted across the picker's renders, as the popover keeps its content
 *  while closed. `sync` renders it with the picker's props of now. */
const kept = h => {
  const props = { ...paneOf(h.tree).props }
  const pane = mount(GatewayPane, props)
  return { async sync() { Object.assign(props, paneOf(h.tree).props); pane.render(); await h.settle() } }
}
const listReads = () => calls.filter(c => c[0] === 'models').length
const ON_GATEWAY = { model: `${GW.id}/anthropic/claude-sonnet-4.5` }
const shut = async h => { all(h.tree, 'Popover')[0].props.onOpenChange({ open: false }); return h.settle() }

test('a picker that was never opened reads no list, though its value is on the gateway; opening it reads one', async () => {
  calls.length = 0
  const h = picker({ value: ON_GATEWAY })
  await h.settle()
  const pane = kept(h)
  await pane.sync()
  assert.equal(listReads(), 0, 'closed: the pane is there, hidden, and asks for nothing')
  await open(h)
  await pane.sync()
  assert.equal(listReads(), 1)
})

test('a list that could not be read is asked for again on the next open, the same pane still showing', async () => {
  calls.length = 0
  LISTING = { models: [], source: 'unavailable', fetched_at: null }
  const h = picker({ value: ON_GATEWAY })
  await open(h)
  const pane = kept(h)
  await pane.sync()
  assert.equal(paneOf(h.tree).props.data.listing.source, 'unavailable')
  LISTING = { models: LIST, source: 'live', fetched_at: 'now' }
  await shut(h); await pane.sync()
  await open(h); await pane.sync()
  assert.equal(listReads(), 2)
  assert.equal(paneOf(h.tree).props.data.listing.source, 'live')
  await shut(h); await pane.sync()
  await open(h); await pane.sync()
  assert.equal(listReads(), 2, 'a list that was read is kept')
})

test('no match says so; a well-formed id the list does not know can be used as typed', async () => {
  const h = picker()
  await open(h)
  gwRow(h.tree).props.onHover(); h.flush()
  paneOf(h.tree).props.onShow(); await h.settle()
  const picked = []
  const loose = drawn(h.tree, { text: 'brand new' })
  assert.match(text(loose.tree), new RegExp(`No ${NAME} model matches “brand new”\\.`))
  assert.match(text(loose.tree), /An exact ID looks like vendor\/model\./)
  assert.equal(all(loose.tree, 'Box').filter(b => b.props.role === 'option').length, 0)
  const exact = drawn(h.tree, { text: 'acme-labs/brand-new-1', onPick: id => picked.push(id) })
  assert.match(text(exact.tree), new RegExp(`Use as typed:acme-labs/brand-new-1A wrong ID fails when it runs, with ${NAME}’s error\\.`))
  all(exact.tree, 'Input')[0].props.onKeyDown({ key: 'Enter', preventDefault() {} })
  assert.deepEqual(picked, ['acme-labs/brand-new-1'])
})

test('the list unavailable: no suggestions, used-before and an exact id still work', async () => {
  LISTING = { models: [], source: 'unavailable', fetched_at: null }
  const h = picker()
  await open(h)
  gwRow(h.tree).props.onHover(); h.flush()
  paneOf(h.tree).props.onShow(); await h.settle()
  LISTING = { models: LIST, source: 'live', fetched_at: 'now' }
  const typed = drawn(h.tree, { text: 'mistralai/mistral-large-3' })
  assert.match(text(typed.tree), new RegExp(`Couldn’t load ${NAME}’s models, so there are no suggestions\\. An exact ID still works\\.`))
  assert.doesNotMatch(text(typed.tree), /No .* model matches/)
  assert.match(text(typed.tree), /Use as typed:mistralai\/mistral-large-3/)
  const empty = drawn(h.tree)
  assert.match(text(empty.tree), /Used before/)
  assert.equal(all(empty.tree, 'Box').filter(b => b.props.role === 'option').length, 1)
})

test('a search that names no gateway offers to look there, and carries the words into the pane', async () => {
  const h = picker()
  await open(h)
  all(h.tree, 'Input')[0].props.onChange({ target: { value: 'llama' } })
  h.flush()
  assert.equal(text(gwRow(h.tree)).replace('›', ''), `Find “llama” on ${NAME}`)
  gwRow(h.tree).props.onPick()
  h.flush()
  assert.equal(paneOf(h.tree).props.text, 'llama')
  all(h.tree, 'Input')[0].props.onChange({ target: { value: NAME.slice(0, 5).toLowerCase() } })
  h.flush()
  assert.equal(text(gwRow(h.tree)).replace('›', ''), NAME, 'named: the row itself')
})

test('not connected: one quiet row, found by its name only, whose pane connects through the picker’s own flow', async () => {
  const asked = []
  const connect = { canConnect: () => null, connect: async p => { asked.push(p); return false }, connectAny: async () => false, test: async () => {} }
  const h = picker({ connectedProviders: ['openai'], connect, value: { model: `${GW.id}/z-ai/glm-5.3` } })
  await h.settle()
  assert.equal(trigger(h.tree).props['aria-label'], `Model: glm-5.3 · via ${NAME}, ${NAME} not connected`)
  await open(h)
  assert.equal(text(gwRow(h.tree)).replace(/[›✓]/, '').replace(/z-ai.*/, ''), `${NAME} · Not connected`)
  const p = drawn(h.tree)
  assert.match(text(p.tree), new RegExp(`${NAME} isn’t connected\\.`))
  assert.equal(all(p.tree, 'Input').length, 0, 'no field for a gateway that cannot run')
  const button = all(p.tree, 'Button', new RegExp(`^Connect ${NAME}$`))[0]
  button.props.onClick()
  await new Promise(r => setTimeout(r, 5))
  assert.deepEqual(asked, [GW.id])
  all(h.tree, 'Input')[0].props.onChange({ target: { value: 'llama' } })
  h.flush()
  assert.equal(gwRow(h.tree), undefined, 'never offered as a place to search')
  // A surface with no connect flow says where to add it, in place of a dead button.
  const none = picker({ connectedProviders: ['openai'] })
  await open(none)
  gwRow(none.tree).props.onHover(); none.flush()
  assert.match(text(drawn(none.tree).tree), /Add it in Settings → AI providers\./)
})

test('key refused: the row and the closed button say so, and the pane replaces the key', async () => {
  KEY = { whose: 'mine', tail: 'sk-or-…9aQz', refused: true }
  const asked = []
  const connect = { canConnect: () => null, connect: async p => { asked.push(p); return false }, connectAny: async () => false, test: async () => {} }
  const h = picker({ connect, value: { model: `${GW.id}/z-ai/glm-5.3` } })
  await h.settle()
  assert.equal(trigger(h.tree).props['aria-label'], `Model: glm-5.3 · via ${NAME}, ${NAME} key refused`, 'known before the picker opens')
  await open(h)
  assert.match(text(gwRow(h.tree)), new RegExp(`${NAME} · Key refused`))
  const p = drawn(h.tree)
  assert.match(text(p.tree), new RegExp(`${NAME} refused your own key ··9aQz\\.`))
  assert.match(text(p.tree), /Its models can’t run until the key is replaced\./)
  all(p.tree, 'Button', /^Replace key$/)[0].props.onClick()
  await new Promise(r => setTimeout(r, 5))
  assert.deepEqual(asked, [GW.id])
  KEY = { whose: 'team', tail: 'sk-or-…k4Tz', refused: false }
})

test('a surface whose roster does not name the gateway does not offer it, whatever is connected', async () => {
  const h = picker({ runnableRuntimes: ['claude', 'codex', 'pi'], value: { model: `${GW.id}/z-ai/glm-5.3` } })
  await open(h)
  assert.match(text(gwRow(h.tree)), /Not available here yet/)
  assert.equal(all(drawn(h.tree).tree, 'Input').length, 0)
  const lit = picker({ runnableRuntimes: ['claude', GW.id] })
  await open(lit)
  assert.equal(text(gwRow(lit.tree)).replace('›', ''), NAME)
})

test('"Use a model ID…" never offers a gateway, shown or not', async () => {
  const typed = await load(`${PICKER}typedId.ts`, { '../../providers/registry': shown })
  assert.deepEqual(typed.typedProviders([...MODELS, row(`${GW.id}/a/b`, GW.id)], () => true), ['openai'])
  const h = picker()
  await open(h)
  options(h.tree).find(r => r.props.id.endsWith('-row-typed')).props.onHover()
  h.flush()
  const pane = all(h.tree, 'TypedIdPane')[0]
  assert.deepEqual(pane.props.providers, ['openai'])
})

test('no scope: the pane still takes a model, with no used-before and no key tail, and reads nothing for them', async () => {
  calls.length = 0
  const h = picker({ scope: undefined })
  await open(h)
  gwRow(h.tree).props.onHover(); h.flush()
  await h.settle()
  assert.deepEqual(calls.filter(c => c[0] !== 'models'), [])
  const p = drawn(h.tree)
  assert.equal(text(all(p.tree, 'Box').find(b => /Billed by/.test(text(b)))), `Billed by ${NAME}`)
  assert.doesNotMatch(text(p.tree), /Used before|remembered here|Loading/)
  assert.equal(all(p.tree, 'Input').length, 1)
})

test('nothing connected but the gateway: the picker opens on it, it does not ask to connect an AI', async () => {
  const h = picker({ connectedProviders: [GW.id] })
  assert.equal(trigger(h.tree).props['aria-label'], 'Model: Choose a model')
})

test('a role on a ticket run offers the gateway: the ticket-run roster names it', async () => {
  const { TICKET_RUN_RUNTIMES } = await loadTs('../src/components/runnableRuntimes.ts')
  const h = picker({ runnableRuntimes: TICKET_RUN_RUNTIMES })
  await open(h)
  assert.equal(text(gwRow(h.tree)).replace('›', ''), NAME)
  gwRow(h.tree).props.onHover(); h.flush()
  assert.equal(all(drawn(h.tree).tree, 'Input').length, 1)
})

test('"Try another model" for an agent on the gateway is its one row and pane, and for another provider has no gateway row', async () => {
  const { agentModels } = await import('../test-support/agent_picker.mjs')
  const { useAgentModelPicker } = await agentModels({ rows: [{ id: 'gpt-6-luna', name: 'Luna', provider: 'openai' }], held: ['openai', GW.id] })
  const picks = []
  const locked = value => mount(p => useAgentModelPicker(p), { scope: { kind: 'workspace', workspaceId: 9 }, projectId: null, workspaceId: 9,
    lockProvider: true, value, onChange: p => picks.push(p) })
  const a = locked({ provider: GW.id, model: 'anthropic/claude-sonnet-4.5', effort: '' })
  await a.settle()
  assert.deepEqual(a.tree.models, [], 'a gateway lists no models')
  assert.equal(a.tree.disabled, false, 'and its picker still opens')
  assert.equal(a.tree.onlyProvider, GW.id)
  const h = mount(ModelPicker, a.tree)
  await open(h)
  assert.deepEqual(options(h.tree).map(r => r.props.id.replace(/^.*-row-/, '')), [`g:${GW.id}`], 'one row: no other provider, no "Use a model ID…"')
  assert.equal(all(drawn(h.tree).tree, 'Input').length, 1, 'another of its models can be typed')
  paneOf(h.tree).props.onPick('qwen/qwen3.8-coder-1')
  assert.deepEqual(picks, [{ provider: GW.id, model: 'qwen/qwen3.8-coder-1', effort: '' }])

  const b = locked({ provider: 'openai', model: 'gpt-6-luna', effort: '' })
  await b.settle()
  const other = mount(ModelPicker, b.tree)
  await open(other)
  assert.equal(gwRow(other.tree), undefined, 'the same login only')
  assert.ok(options(other.tree).some(r => /Luna/.test(text(r))))
})
