// A workspace whose only AI is a GATEWAY (a provider with no built-in harness, its models typed
// in the one model picker) creates a project on it. Five claims:
//
//   1. "Which AI builds this project?" offers every gateway the app offers, by its registry
//      name and blurb: connected ones before the vendors still to connect, "Not connected"
//      said like a vendor's, a hidden provider never.
//   2. Choosing one asks for its model in THE model picker, locked to it, for the wizard's
//      workspace -- and Create waits for that model.
//   3. Create makes the person's harness on that model the way "My model" does (found again on
//      a retry), and the project is created on it.
//   4. The choice is asked "Use this AI for" like any AI the draft holds.
//   5. For the whole workspace, where the Varic server refuses one person's own harness as
//      everyone's, the team's is made on the same roles and chosen.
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
const GATEWAY_DEF = R.REGISTRY.find(p => p.live_models && !p.builtin && !p.hidden)
const GATEWAY = GATEWAY_DEF.id
const VENDOR = R.REGISTRY.find(p => p.builtin && !p.live_models)
const MODEL = `${GATEWAY}/meta-llama/llama-4-maverick`
const L = await loadTs(`../src/${MODAL}aiLane.ts`)
const G = await loadTs(`../src/${MODAL}stepGate.ts`)
const S = await loadTs(`../src/${MODAL}aiScope.ts`)

const VENDOR_AI = { id: 'vendor-ai', name: 'Vendor AI', provider: VENDOR.id, description: 'one vendor' }
const OTHER_AI = { id: 'other-ai', name: 'Other AI', provider: 'other', description: 'another vendor' }
const CREW = { id: 'crew', name: 'A + B', provider: '', description: 'a mixed crew' }
const items = (connected, lane = L) => lane.aiItems([VENDOR_AI, OTHER_AI, CREW], new Set(connected), () => null)

// ── 1. the option ─────────────────────────────────────────────────────────────

test('a connected gateway is offered by its registry name and blurb, before the vendors still to connect', () => {
  const list = items([GATEWAY])
  const row = list.find(i => i.value === GATEWAY)
  assert.deepEqual(row, { value: GATEWAY, label: GATEWAY_DEF.label, subtext: GATEWAY_DEF.methods[0].blurb, connected: true })
  assert.deepEqual(list.map(i => i.value), [GATEWAY, 'vendor-ai', 'other-ai', L.MY_MODEL, 'crew'])
})

test('one not connected says so like a vendor, after what is connected; My model stays after the vendors (R549)', () => {
  const list = items([VENDOR.id])
  assert.deepEqual(list.map(i => [i.value, i.connected]),
    [['vendor-ai', true], ['other-ai', false], [GATEWAY, false], [L.MY_MODEL, true], ['crew', true]])
})

test('a hidden provider is never offered', async () => {
  const hidden = { ...R, PROVIDERS: R.REGISTRY.map(p => (p.id === GATEWAY ? { ...p, hidden: true } : p)).filter(p => !p.hidden) }
  const lane = await load(src(`${MODAL}aiLane.ts`), {
    '../../../providers/registry': hidden,
    '../../../components/ModelPicker/gateway': await loadTs('../src/components/ModelPicker/gateway.ts'),
  })
  assert.equal(items([GATEWAY], lane).some(i => i.value === GATEWAY), false)
  assert.equal(lane.picksModel(GATEWAY), false)
})

test('the picker follows what is connected: a vendor’s built-in, else the gateway', () => {
  assert.equal(L.followed([VENDOR_AI, CREW], new Set([VENDOR.id, GATEWAY])), 'vendor-ai')
  assert.equal(L.followed([VENDOR_AI, CREW], new Set([GATEWAY])), GATEWAY)
  assert.equal(L.followed([VENDOR_AI, CREW], new Set()), undefined)
})

// ── 2. the model, and the gate ────────────────────────────────────────────────

test('only a gateway asks for a model, and only its own model answers', () => {
  assert.equal(L.picksModel(GATEWAY), true)
  assert.equal(L.picksModel(L.MY_MODEL), false, 'My model takes the model its Test server passed')
  assert.equal(L.picksModel(VENDOR.id), false)
  assert.equal(L.picksModel('vendor-ai'), false)
  assert.equal(L.modelOn(GATEWAY, MODEL), MODEL)
  assert.equal(L.modelOn(GATEWAY, ''), '')
  assert.equal(L.modelOn('vendor-ai', MODEL), '', 'a model picked for the gateway is not another choice’s')
})

test('Create waits for the model, on the step that draws its picker', () => {
  const form = { isNameEmpty: false, isDesktopLocal: false, folderReady: false, isRepoValid: true, isRepoMissing: false,
    envInvalid: false, harnessMissing: false, serverUnready: false }
  assert.equal(G.canSubmit({ ...form, modelMissing: true }), false)
  assert.equal(G.canLeaveProjectStep({ ...form, modelMissing: true }), true)
  assert.equal(G.canSubmit({ ...form, modelMissing: false }), true)
})

test('the step says what is missing: the model, or first the connection', () => {
  const name = GATEWAY_DEF.label
  assert.equal(L.accessNotice({ harnessId: GATEWAY, harnessesFailed: false, missing: [], needsModel: name }),
    `Choose the ${name} model that builds this project.`)
  assert.equal(L.accessNotice({ harnessId: GATEWAY, harnessesFailed: false, missing: [name], needsModel: name }),
    `${name} isn’t connected yet. Connect it below, then choose its model.`)
  assert.equal(L.accessNotice({ harnessId: GATEWAY, harnessesFailed: false, missing: [] }), null)
})

test('the model field is THE model picker, locked to the gateway, for the wizard’s workspace', async () => {
  const { AiModelField } = await load(src(`${MODAL}AiModelField.tsx`), { '../../../providers/registry': R })
  const picked = []
  const tree = mount(AiModelField, { provider: GATEWAY, value: MODEL, onChange: m => picked.push(m), workspaceId: 9, disabled: false }).tree
  const picker = [...walk(tree)].find(n => kind(n) === 'ModelPicker')
  assert.equal(picker.props.onlyProvider, GATEWAY)
  assert.deepEqual(picker.props.models, [])
  assert.deepEqual(picker.props.connectedProviders, [GATEWAY])
  assert.deepEqual(picker.props.scope, { workspaceId: 9 })
  assert.deepEqual(picker.props.value, { model: MODEL })
  assert.equal(picker.props.hideThinking, true, 'a harness made here stores no effort')
  picker.props.onChange({ model: MODEL, provider: GATEWAY })
  assert.deepEqual(picked, [MODEL])
  assert.equal(tree.props.label, `${GATEWAY_DEF.label} model`)
  assert.equal(tree.props.required, true)
})

// ── 3 + 4. the real hook: what Create sends ───────────────────────────────────

const acme = { id: 9, name: 'Acme', status: 'active', is_active: true, harness_id: null }

async function wizard({ held = [GATEWAY], mine = [], editing = null } = {}) {
  const calls = []
  const builtin = { id: 'vendor-ai', name: 'Vendor AI', provider: VENDOR.id, listed: true, is_builtin: true }
  const devtoolsService = {
    listHarnesses: (...args) => { calls.push(['listHarnesses', ...args]); return Promise.resolve({ harnesses: [builtin, ...mine], models: [] }) },
    createHarness: (...args) => { calls.push(['createHarness', ...args]); return Promise.resolve({ id: 'made', ...args[1] }) },
    getModelAccessOptions: () => Promise.resolve({ subscription_available: false }),
    listWorkspaces: () => Promise.resolve([acme]),
    getWorkspaceKeys: () => Promise.resolve({ keys: held.map(provider => ({ provider })) }),
  }
  const [connections, providers, claudeAccess, activeWorkspace, appEnv, apiError, gateway, shortName] = await Promise.all([
    load(src('hooks/useProviderConnections.ts')),
    loadTs('../src/components/ProviderConnections/providers.ts'),
    loadTs('../src/components/ClaudeAccess/claudeAccess.ts'),
    loadTs('../src/utils/activeWorkspace.ts'),
    loadTs('../src/utils/appEnv.ts'),
    loadTs('../src/utils/apiError.ts'),
    loadTs('../src/components/ModelPicker/gateway.ts'),
    loadTs('../src/components/ModelPicker/shortName.ts'),
  ])
  const harnessDefs = await load(src('pages/DevToolsPage/Harness/harnessDefs.ts'), {
    '../../../providers/registry': R, '../../../components/ModelPicker/gateway': gateway,
    '../../../components/ModelPicker/shortName': shortName, '../../../components/runnableRuntimes': { TICKET_RUN_RUNTIMES: [] },
  })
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
    '../../../hooks/useGitHubConnect': { useGitHubConnect: () => ({ grant: null, phase: 'idle', connectId: '' }) },
    '../../../components/ConnectProvider/server/useEndpointChecks': { useEndpointChecks: () => ({ run: null, running: false, clear() {}, start() {} }) },
    '../../../components/ConnectProvider/server/endpointChecks': { canSave: () => false, staleFor: () => false },
    '../../DevToolsPage/Harness/harnessDefs': harnessDefs,
  })
  const submitted = []
  const onSubmit = (...args) => { submitted.push(args); return Promise.resolve({ ok: true }) }
  const h = mount(useProjectModalState, { isOpen: true, onClose() {}, onSubmit, ...(editing ? { initialValues: editing } : {}) })
  await h.settle()
  if (!editing) { h.tree.setName('demo'); h.tree.setGithubRepo('acme/demo'); h.flush() }
  return { h, submitted, calls }
}
const option = (h, value) => h.tree.harnessItems.find(i => i.value === value)

test('a workspace holding only the gateway’s key: it is offered connected, chosen, and Create waits for a model', async () => {
  const { h, submitted } = await wizard()
  assert.equal(option(h, GATEWAY).label, GATEWAY_DEF.label)
  assert.equal(option(h, GATEWAY).endLabel, undefined, 'connected: no "Not connected"')
  assert.ok(option(h, 'vendor-ai').endLabel, 'the vendor is still to connect')
  assert.equal(h.tree.harnessItems[0].value, GATEWAY, 'what is connected comes first')
  assert.equal(h.tree.harnessId, GATEWAY, 'the picker follows the one thing connected')
  assert.equal(h.tree.aiModelFor, GATEWAY)
  assert.equal(h.tree.isValid, false)
  assert.match(h.tree.aiNotice, /^Choose the .* model that builds this project\.$/)
  h.tree.handleSubmit(); await h.settle()
  assert.equal(submitted.length, 0, 'nothing is created with no model')
  h.tree.setAiModel(MODEL); h.flush()
  assert.equal(h.tree.isValid, true)
  assert.equal(h.tree.aiNotice, null)
})

test('Edit project asks for no AI: Save is open with a gateway key held, beside a vendor’s or alone', async () => {
  for (const held of [[GATEWAY], [VENDOR.id, GATEWAY]]) {
    const { h, submitted } = await wizard({ held, editing: { name: 'demo', github_repo: 'acme/demo' } })
    assert.equal(h.tree.harnessId, '', 'nothing is chosen on a screen that draws no AI picker')
    assert.equal(h.tree.isValid, true)
    h.tree.handleSubmit(); await h.settle()
    assert.equal(submitted.length, 1)
  }
})

test('a gateway not connected is offered like a vendor: "Not connected", no model asked for yet', async () => {
  const { h } = await wizard({ held: [] })
  assert.ok(option(h, GATEWAY).endLabel)
  assert.equal(h.tree.harnessId, '', 'nothing connected: nothing is chosen for the person')
  h.tree.setHarnessId(GATEWAY); h.flush()
  assert.equal(h.tree.aiModelFor, '', 'the picker waits for the connection')
  assert.equal(h.tree.isValid, false)
  assert.match(h.tree.aiNotice, /isn’t connected yet\. Connect it below, then choose its model\.$/)
  assert.deepEqual(h.tree.aiLanes, [GATEWAY], 'its card below is the one marked as needed')
})

test('Create makes the person’s harness on the model, every role on it, and creates the project on it', async () => {
  const { h, submitted, calls } = await wizard()
  h.tree.setAiModel(MODEL); h.flush()
  h.tree.handleSubmit(); await h.settle()
  const made = calls.filter(c => c[0] === 'createHarness')
  assert.equal(made.length, 1)
  const [, projectId, body] = made[0]
  assert.equal(projectId, null)
  assert.equal(body.workspace_id, undefined, 'the project’s harness is the person’s own, as My model’s is')
  assert.equal(body.name, `${GATEWAY_DEF.label} · llama-4-maverick`)
  assert.deepEqual([body.worker_model, body.review_model], [MODEL, MODEL])
  assert.deepEqual(body.agent_models, { sherlock: MODEL, bughunter: MODEL, architect: MODEL, auditor: MODEL })
  assert.equal(submitted.length, 1)
  assert.equal(submitted[0][6], 'made', 'the create names the harness just made')
  assert.equal(submitted[0][14], undefined, 'no server is stored: this is not My model')
})

test('a retry finds the harness already made on that model, and makes no second one', async () => {
  const own = { id: 'kept', name: 'x', is_builtin: false, worker_model: MODEL, review_model: MODEL }
  const { h, submitted, calls } = await wizard({ mine: [own] })
  h.tree.setAiModel(MODEL); h.flush()
  h.tree.handleSubmit(); await h.settle()
  assert.deepEqual(calls.filter(c => c[0] === 'createHarness'), [])
  assert.equal(submitted[0][6], 'kept')
})

test('the model chosen is an AI the draft holds: "Use this AI for" is asked, the workspace by default', async () => {
  assert.equal(S.draftHoldsAi({ keys: false, claudeOwn: { api_key: false, subscription: false }, server: false, model: true }), true)
  const { h, submitted } = await wizard()
  assert.equal(h.tree.holdsAi, false)
  h.tree.setAiModel(MODEL); h.flush()
  assert.equal(h.tree.holdsAi, true)
  h.tree.handleSubmit(); await h.settle()
  assert.deepEqual([submitted[0][15], submitted[0][16]], ['workspace', 9])
})

test('"This project only" keeps it on the project', async () => {
  const { h, submitted } = await wizard()
  h.tree.setAiModel(MODEL); h.tree.setAiScope('project'); h.flush()
  h.tree.handleSubmit(); await h.settle()
  assert.deepEqual([submitted[0][15], submitted[0][16]], ['project', undefined])
})

// ── 5. the whole workspace ────────────────────────────────────────────────────

const ws = { id: 9, name: 'Acme', status: 'active', is_active: true, harness_id: null }
const MINE = { id: 'mine', name: `${GATEWAY_DEF.label} · llama-4-maverick`, description: 'd', is_builtin: false, worker_model: MODEL,
  review_model: MODEL, worker_effort: null, review_effort: null, premap_enabled: true, arch_review_enabled: true, agent_models: { auditor: MODEL } }
const refusal = (detail) => ({ response: { data: { detail } } })

async function extras({ refuse = true, harnesses = [MINE], fail = {} } = {}) {
  const calls = []
  const devtoolsService = {
    listWorkspaces: () => Promise.resolve([ws]),
    listHarnesses: (...args) => { calls.push(['listHarnesses', ...args]); return Promise.resolve({ harnesses, models: [] }) },
    createHarness: (...args) => { calls.push(['createHarness', ...args]); return 'createHarness' in fail ? Promise.reject(fail.createHarness) : Promise.resolve({ id: 'team-made' }) },
    setDefaultHarness: (id, harnessId) => {
      calls.push(['setDefaultHarness', id, harnessId])
      const own = harnesses.some(h => h.id === harnessId && !h.is_builtin && !h.team)
      return refuse && own ? Promise.reject(refusal('A harness of your own runs only your work. Make it a team harness to use it for everyone.')) : Promise.resolve({})
    },
  }
  const [routeCaveat, apiError] = await Promise.all([loadTs('../src/utils/routeCaveat.ts'), loadTs('../src/utils/apiError.ts')])
  const X = await load(src('pages/ProjectsPage/createExtras.ts'), {
    '../../services/devtoolsService': { devtoolsService },
    '../../services/endpointService': { endpointService: {} },
    '../../utils/routeCaveat': routeCaveat,
    '../../utils/apiError': apiError,
  })
  return { X, calls }
}

test('the Varic server refuses one person’s harness as everyone’s: the team’s is made on the same roles and chosen', async () => {
  const { X, calls } = await extras()
  assert.equal(await X.storeCreateExtras(7, { harnessId: 'mine' }, 'workspace', 9), null)
  assert.deepEqual(calls, [
    ['setDefaultHarness', 9, 'mine'],
    ['listHarnesses', null, 9],
    ['createHarness', null, { workspace_id: 9, name: MINE.name, description: 'd', worker_model: MODEL, review_model: MODEL,
      worker_effort: '', review_effort: '', premap_enabled: true, arch_review_enabled: true, agent_models: { auditor: MODEL } }],
    ['setDefaultHarness', 9, 'team-made'],
  ])
})

test('a team harness already on those models is chosen, not made twice', async () => {
  const { X, calls } = await extras({ harnesses: [MINE, { ...MINE, id: 'ours', team: true }] })
  assert.equal(await X.storeCreateExtras(7, { harnessId: 'mine' }, 'workspace', 9), null)
  assert.deepEqual(calls.filter(c => c[0] === 'createHarness'), [])
  assert.deepEqual(calls.at(-1), ['setDefaultHarness', 9, 'ours'])
})

test('on this computer the person’s own is taken as it is: no team harness is asked for', async () => {
  const { X, calls } = await extras({ refuse: false })
  assert.equal(await X.storeCreateExtras(7, { harnessId: 'mine' }, 'workspace', 9), null)
  assert.deepEqual(calls, [['setDefaultHarness', 9, 'mine']])
})

test('a team harness that could not be made is said, on a project that was still created', async () => {
  const { X } = await extras({ fail: { createHarness: refusal('Not found') } })
  const caveat = await X.storeCreateExtras(7, { harnessId: 'mine' }, 'workspace', 9)
  assert.match(caveat.parts.join(' '), /Not found/)
})
