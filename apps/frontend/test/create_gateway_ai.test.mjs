// A workspace whose only AI is a GATEWAY (a provider with no catalog of its own, its models typed
// in the one model picker) creates a project on it. Four claims:
//
//   1. "Which AI builds this project?" offers every gateway the app offers, by its registry
//      name and blurb: connected ones before the providers still to connect, "Not connected"
//      said like a vendor's, a hidden provider never.
//   2. Choosing one asks for its model in THE model picker, locked to it, for the wizard's
//      workspace -- and Create waits for that model.
//   3. Create sends that model as the project's model.
//   4. The choice is asked "Use this AI for" like any AI the draft holds.
//
// Run: node --test apps/frontend/test/create_gateway_ai.test.mjs

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { kind, load, mount, walk } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

globalThis.window ??= globalThis
delete window.varic // the web: every project is a cloud one

const src = (rel) => fileURLToPath(new URL(`../src/${rel}`, import.meta.url))
const MODAL = 'pages/ProjectsPage/ProjectModal/'
const R = await loadTs('../src/providers/registry.ts')
const gateway = await loadTs('../src/components/ModelPicker/gateway.ts')
const GATEWAY_DEF = R.REGISTRY.find(p => p.live_models && !p.hidden)
const GATEWAY = GATEWAY_DEF.id
const VENDOR = R.PROVIDERS.find(p => !p.live_models && p.id !== 'endpoint')
const MODEL = `${GATEWAY}/meta-llama/llama-4-maverick`
const L = await loadTs(`../src/${MODAL}aiLane.ts`)
const G = await loadTs(`../src/${MODAL}stepGate.ts`)
const S = await loadTs(`../src/${MODAL}aiScope.ts`)

const items = (connected, lane = L) => lane.aiItems(new Set(connected))

// ── 1. the option ─────────────────────────────────────────────────────────────

test('a connected gateway is offered by its registry name and blurb, before the providers still to connect', () => {
  const list = items([GATEWAY])
  assert.deepEqual(list[0], { value: GATEWAY, label: GATEWAY_DEF.label, subtext: GATEWAY_DEF.methods[0].blurb, connected: true })
  assert.equal(list.at(-1).value, L.MY_MODEL)
  assert.ok(list.slice(1, -1).every(i => !i.connected), 'the rest are still to connect')
})

test('one not connected says so like a vendor, after what is connected; My model stays last (R549)', () => {
  const list = items([VENDOR.id])
  assert.deepEqual(list[0], { value: VENDOR.id, label: VENDOR.label, subtext: VENDOR.methods[0]?.blurb ?? '', connected: true })
  assert.equal(list.find(i => i.value === GATEWAY).connected, false)
  assert.deepEqual([list.at(-1).value, list.at(-1).connected], [L.MY_MODEL, true])
})

test('a hidden provider is never offered', async () => {
  const hidden = { ...R, PROVIDERS: R.PROVIDERS.filter(p => p.id !== GATEWAY) }
  const lane = await load(src(`${MODAL}aiLane.ts`), {
    '../../../providers/registry': hidden,
    '../../../components/ModelPicker/gateway': gateway,
  })
  assert.equal(items([GATEWAY], lane).some(i => i.value === GATEWAY), false)
  assert.equal(lane.picksModel(GATEWAY), false)
})

test('the picker follows what is connected: a vendor, else the gateway', () => {
  assert.equal(L.followed(new Set([VENDOR.id, GATEWAY])), VENDOR.id)
  assert.equal(L.followed(new Set([GATEWAY])), GATEWAY)
  assert.equal(L.followed(new Set()), undefined)
})

// ── 2. the model, and the gate ────────────────────────────────────────────────

test('a gateway’s model is typed, and only its own model answers', () => {
  assert.equal(L.picksModel(GATEWAY), true)
  assert.equal(L.picksModel(L.MY_MODEL), false, 'My model takes the model its Test server passed')
  assert.equal(L.picksModel(VENDOR.id), false)
  assert.equal(L.modelOn(GATEWAY, MODEL), MODEL)
  assert.equal(L.modelOn(GATEWAY, ''), '')
  assert.equal(L.modelOn(VENDOR.id, MODEL), '', 'a model picked for the gateway is not another choice’s')
  assert.equal(L.chosenModel(GATEWAY, '', MODEL, []), MODEL)
})

test('Create waits for the model, on the step that draws its picker', () => {
  const form = { isNameEmpty: false, isDesktopLocal: false, folderReady: false, repoReady: true,
    envInvalid: false, serverUnready: false }
  assert.equal(G.canSubmit({ ...form, modelMissing: true }), false)
  assert.equal(G.canLeaveProjectStep({ ...form, modelMissing: true }), true)
  assert.equal(G.canSubmit({ ...form, modelMissing: false }), true)
})

test('the step says what is missing: the model, or first the connection', () => {
  const name = GATEWAY_DEF.label
  assert.equal(L.accessNotice({ choice: GATEWAY, listFailed: false, missing: [], needsModel: name }),
    `Choose the ${name} model that builds this project.`)
  assert.equal(L.accessNotice({ choice: GATEWAY, listFailed: false, missing: [name], needsModel: name }),
    `${name} isn’t connected yet. Connect it below, then choose its model.`)
  assert.equal(L.accessNotice({ choice: GATEWAY, listFailed: true, missing: [] }), null, 'the catalog is not a gateway’s list')
})

const MODEL_FIELD_MODS = {
  '../../../providers/registry': R,
  '../../../components/ModelPicker/gateway': gateway,
  '../../../components/ScopeModelField': { MODEL_LABEL: 'Pre-selected model', ModelNote: function ModelNote() { return null } },
}

test('the model field is THE model picker, locked to the gateway, for the wizard’s workspace', async () => {
  const { ModelField } = await load(src(`${MODAL}ModelField.tsx`), MODEL_FIELD_MODS)
  const picked = []
  const tree = mount(ModelField, { choice: GATEWAY, value: MODEL, onChange: m => picked.push(m), catalog: [], served: '',
    connected: true, workspaceId: 9, disabled: false }).tree
  const picker = [...walk(tree)].find(n => kind(n) === 'ModelPicker')
  assert.equal(picker.props.onlyProvider, GATEWAY)
  assert.deepEqual(picker.props.models, [])
  assert.deepEqual(picker.props.connectedProviders, [GATEWAY])
  assert.deepEqual(picker.props.scope, { workspaceId: 9 })
  assert.deepEqual(picker.props.value, { model: MODEL })
  assert.equal(picker.props.hideThinking, true)
  picker.props.onChange({ model: MODEL, provider: GATEWAY })
  assert.deepEqual(picked, [MODEL])
  const note = [...walk(tree)].find(n => kind(n) === 'ModelNote')
  assert.equal(note.props.scope, 'project')
  assert.equal(picker.props.ariaLabel, 'Pre-selected model')
})

test('a vendor’s model field lists only that vendor’s catalog rows; a gateway not connected asks for the connection first', async () => {
  const { ModelField } = await load(src(`${MODAL}ModelField.tsx`), MODEL_FIELD_MODS)
  const catalog = [{ id: 'a', provider: VENDOR.id }, { id: 'b', provider: 'other' }]
  const vendor = mount(ModelField, { choice: VENDOR.id, value: 'a', onChange() {}, catalog, served: '', connected: false, disabled: false }).tree
  assert.deepEqual([...walk(vendor)].find(n => kind(n) === 'ModelPicker').props.models, [catalog[0]])
  const waiting = mount(ModelField, { choice: GATEWAY, value: '', onChange() {}, catalog, served: '', connected: false, disabled: false }).tree
  assert.equal([...walk(waiting)].some(n => kind(n) === 'ModelPicker'), false)
})

// ── 3 + 4. the real hook: what Create sends ───────────────────────────────────

const acme = { id: 9, name: 'Acme', status: 'active', is_active: true, model: '' }

async function wizard({ held = [GATEWAY], editing = null } = {}) {
  const calls = []
  const models = [{ id: 'vendor-cheap', name: 'Cheap', provider: VENDOR.id, tier: 'cheap' },
    { id: 'vendor-mid', name: 'Mid', provider: VENDOR.id, tier: 'mid' }]
  const devtoolsService = {
    listModels: (...args) => { calls.push(['listModels', ...args]); return Promise.resolve({ models }) },
    getModelAccessOptions: () => Promise.resolve({ subscription_available: false }),
    listWorkspaces: () => Promise.resolve([acme]),
    getWorkspaceKeys: () => Promise.resolve({ keys: held.map(provider => ({ provider })) }),
  }
  const [connections, providers, claudeAccess, activeWorkspace, appEnv, apiError, modelCatalog] = await Promise.all([
    load(src('hooks/useProviderConnections.ts')),
    loadTs('../src/components/ProviderConnections/providers.ts'),
    loadTs('../src/components/ClaudeAccess/claudeAccess.ts'),
    loadTs('../src/utils/activeWorkspace.ts'),
    loadTs('../src/utils/appEnv.ts'),
    loadTs('../src/utils/apiError.ts'),
    loadTs('../src/components/modelCatalog.ts'),
  ])
  const { useProjectModalState } = await load(src(`${MODAL}state.tsx`), {
    '../../../hooks/useProviderConnections': connections,
    '../../../components/ProviderConnections': providers,
    '../../../providers/registry': R,
    '../../../components/ModelPicker/gateway': gateway,
    '../../../components/ClaudeAccess/claudeAccess': claudeAccess,
    '../../../utils/activeWorkspace': activeWorkspace,
    '../../../utils/appEnv': appEnv,
    '../../../utils/apiError': apiError,
    '../../../services/devtoolsService': { devtoolsService },
    '../../../services/endpointService': { endpointService: { get: async () => ({ connected: false, host: '' }) } },
    './RepositoryStep': { useRepoPick: () => ({ pick: 'acme/demo', ready: true }) },
    '../../../components/ConnectProvider/server/useEndpointChecks': { useEndpointChecks: () => ({ run: null, running: false, clear() {}, start() {} }) },
    '../../../components/ConnectProvider/server/endpointChecks': { canSave: () => false, staleFor: () => false },
    '../../../components/modelCatalog': modelCatalog,
  })
  const submitted = []
  const onSubmit = (...args) => { submitted.push(args); return Promise.resolve({ ok: true }) }
  const h = mount(useProjectModalState, { isOpen: true, onClose() {}, onSubmit, ...(editing ? { initialValues: editing } : {}) })
  await h.settle()
  if (!editing) { h.tree.setName('demo'); h.flush() }
  return { h, submitted, calls }
}

const option = (h, value) => h.tree.aiChoices.find(i => i.value === value)

test('a workspace holding only the gateway’s key: it is offered connected, chosen, and Create waits for a model', async () => {
  const { h, submitted } = await wizard()
  assert.equal(option(h, GATEWAY).label, GATEWAY_DEF.label)
  assert.equal(option(h, GATEWAY).endLabel, undefined, 'connected: no "Not connected"')
  assert.ok(option(h, VENDOR.id).endLabel, 'the vendor is still to connect')
  assert.equal(h.tree.aiChoices[0].value, GATEWAY, 'what is connected comes first')
  assert.equal(h.tree.aiChoice, GATEWAY, 'the picker follows the one thing connected')
  assert.equal(h.tree.isValid, false)
  assert.match(h.tree.aiNotice, /^Choose the .* model that builds this project\.$/)
  h.tree.handleSubmit(); await h.settle()
  assert.equal(submitted.length, 0, 'nothing is created with no model')
  h.tree.setModel(MODEL); h.flush()
  assert.equal(h.tree.isValid, true)
  assert.equal(h.tree.aiNotice, null)
})

test('Edit project asks for no AI: Save is open with a gateway key held, beside a vendor’s or alone', async () => {
  for (const held of [[GATEWAY], [VENDOR.id, GATEWAY]]) {
    const { h, submitted } = await wizard({ held, editing: { id: 1, name: 'demo' } })
    assert.equal(h.tree.aiChoice, '', 'nothing is chosen on a screen that draws no AI picker')
    assert.equal(h.tree.isValid, true)
    h.tree.handleSubmit(); await h.settle()
    assert.equal(submitted.length, 1)
  }
})

test('a gateway not connected is offered like a vendor: "Not connected", no model asked for yet', async () => {
  const { h } = await wizard({ held: [] })
  assert.ok(option(h, GATEWAY).endLabel)
  assert.equal(h.tree.aiChoice, '', 'nothing connected: nothing is chosen for the person')
  h.tree.setAiChoice(GATEWAY); h.tree.setAiTouched(true); h.flush()
  assert.equal(h.tree.isValid, false)
  assert.match(h.tree.aiNotice, /isn’t connected yet\. Connect it below, then choose its model\.$/)
  assert.deepEqual(h.tree.aiLanes, [GATEWAY], 'its card below is the one marked as needed')
})

test('a vendor chosen opens on its balanced model, and Create sends it', async () => {
  const { h, submitted } = await wizard({ held: [VENDOR.id] })
  assert.equal(h.tree.aiChoice, VENDOR.id)
  assert.equal(h.tree.model, 'vendor-mid')
  h.tree.handleSubmit(); await h.settle()
  assert.equal(submitted[0][4], 'vendor-mid')
})

test('Create sends the gateway’s model as the project’s, and stores no server', async () => {
  const { h, submitted, calls } = await wizard()
  h.tree.setModel(MODEL); h.flush()
  h.tree.handleSubmit(); await h.settle()
  assert.equal(submitted.length, 1)
  assert.equal(submitted[0][4], MODEL)
  assert.equal(submitted[0][11], undefined, 'no server is stored: this is not My model')
  assert.deepEqual(calls, [['listModels', null]], 'the wizard writes nothing of its own before Create')
})

test('the model chosen is an AI the draft holds: "Use this AI for" is asked, the workspace by default', async () => {
  assert.equal(S.draftHoldsAi({ keys: false, claudeOwn: { api_key: false, subscription: false }, server: false, model: true }), true)
  const { h, submitted } = await wizard()
  assert.equal(h.tree.holdsAi, false)
  h.tree.setModel(MODEL); h.flush()
  assert.equal(h.tree.holdsAi, true)
  h.tree.handleSubmit(); await h.settle()
  assert.deepEqual([submitted[0][12], submitted[0][13]], ['workspace', 9])
})

test('"This project only" keeps it on the project', async () => {
  const { h, submitted } = await wizard()
  h.tree.setModel(MODEL); h.tree.setAiScope('project'); h.flush()
  h.tree.handleSubmit(); await h.settle()
  assert.deepEqual([submitted[0][12], submitted[0][13]], ['project', undefined])
})
