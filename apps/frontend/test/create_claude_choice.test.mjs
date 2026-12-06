// How a project not yet created pays for Claude follows what the wizard HOLDS, not what it held.
// The lane filled last is the choice — and when that lane is emptied again (Sign out, Remove
// key) the choice moves to the other lane if it holds a credential, else back to the default
// (`createDefault`: what the workspace holds). Create never sends `model_access` for a
// credential that is no longer there while silently dropping the one that is.
//
// The real hook runs here (`useCreateClaudeAccess` on `useProviderConnections`), driven the way
// the lanes drive it: a pasted key, a sign-in parked in the shell, a remove.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { load, mount } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

globalThis.window ??= globalThis
// The desktop bridge, read when the modal's `types.ts` loads: a sign-in parks its token in MAIN.
window.varic = { generateSubscriptionTokenPending: () => Promise.resolve({ ok: true }), cancelPendingToken: () => Promise.resolve({ ok: true }) }

const src = (rel) => fileURLToPath(new URL(`../src/${rel}`, import.meta.url))
const ws = { id: 9, name: 'Acme', status: 'active', is_active: true }
const KEY = 'sk-ant-api03-0123456789abcdef'

async function hook({ workspaceHolds = [], sources = {}, harnessesFail = false } = {}) {
  const devtoolsService = {
    getModelAccessOptions: () => Promise.resolve({ subscription_available: true }),
    listWorkspaces: () => Promise.resolve([ws]),
    getWorkspaceKeys: () => Promise.resolve({ keys: workspaceHolds.map(provider => ({ provider })) }),
    // Whose key acts per provider in the workspace the create lands in (`key_sources`).
    listHarnesses: (_project, workspaceId) => (harnessesFail ? Promise.reject(new Error('down'))
      : Promise.resolve({ harnesses: [], key_sources: workspaceId === ws.id ? sources : {} })),
  }
  const [connections, providers, claudeAccess, activeWorkspace, keyLookup] = await Promise.all([
    load(src('hooks/useProviderConnections.ts')),
    loadTs('../src/components/ProviderConnections/providers.ts'),
    loadTs('../src/components/ClaudeAccess/claudeAccess.ts'),
    loadTs('../src/utils/activeWorkspace.ts'),
    loadTs('../src/utils/keyLookup.ts'),
  ])
  const { useCreateClaudeAccess } = await load(src('pages/ProjectsPage/ProjectModal/claudeChoice.ts'), {
    '../../../hooks/useProviderConnections': connections,
    '../../../components/ProviderConnections': providers,
    '../../../components/ClaudeAccess/claudeAccess': claudeAccess,
    '../../../utils/activeWorkspace': activeWorkspace,
    '../../../utils/keyLookup': keyLookup,
    '../../../services/devtoolsService': { devtoolsService },
  })
  const h = mount(useCreateClaudeAccess, { isOpen: true, isCloudFlow: false })
  await h.settle()
  return h
}

const pasteKey = (h) => {
  h.tree.lanes.api_key.tokenChange('anthropic', KEY); h.flush()
  h.tree.lanes.api_key.saveToken('anthropic'); h.flush()
}
const signIn = async (h) => { h.tree.lanes.subscription.connect('anthropic'); h.flush(); await h.settle() }

test('a key, then a sign-in, then Sign out: Create sends the key it still holds', async () => {
  const h = await hook()
  pasteKey(h)
  assert.deepEqual(h.tree.payload, { modelAccess: 'api_key', anthropicKey: KEY })
  await signIn(h)
  assert.equal(h.tree.payload.modelAccess, 'subscription', 'the lane filled last is the choice')
  assert.equal(h.tree.own.subscription, true)
  h.tree.lanes.subscription.remove('anthropic'); h.flush()
  assert.deepEqual(h.tree.payload, { modelAccess: 'api_key', anthropicKey: KEY }, 'the choice follows the credential still held')
  assert.equal(h.tree.delivers, true)
})

test("the workspace's subscription, a pasted key, then Remove key: back to the workspace's plan", async () => {
  const h = await hook({ workspaceHolds: ['subscription'] })
  assert.deepEqual(h.tree.held, ['subscription'])
  assert.equal(h.tree.payload.modelAccess, 'subscription', 'what the workspace holds is the default')
  pasteKey(h)
  assert.deepEqual(h.tree.payload, { modelAccess: 'api_key', anthropicKey: KEY })
  h.tree.lanes.api_key.remove('anthropic'); h.flush()
  assert.deepEqual(h.tree.payload, { modelAccess: 'subscription', oauthToken: undefined })
  assert.equal(h.tree.delivers, true, 'the workspace supplies it')
})

// The default here is NOT the emptied lane (the workspace holds a key, so `createDefault` is
// 'api_key'): a choice that stayed on the signed-out lane would say 'subscription' and deliver
// nothing.
test("an emptied lane with no other lane holding goes back to the default: the workspace's key", async () => {
  const h = await hook({ workspaceHolds: ['anthropic'] })
  assert.deepEqual(h.tree.held, ['api_key'])
  await signIn(h)
  assert.equal(h.tree.payload.modelAccess, 'subscription')
  h.tree.lanes.subscription.remove('anthropic'); h.flush()
  assert.deepEqual(h.tree.payload, { modelAccess: 'api_key', anthropicKey: undefined })
  assert.equal(h.tree.delivers, true, 'the workspace supplies it')
})

// The desktop: this computer holds no key of its own and the TEAM holds them. Local work spends
// the team's through the Varic server, so the wizard reads them as connected -- any provider.
const GATEWAY = (await loadTs('../src/providers/registry.ts')).REGISTRY.find(p => p.live_models && !p.builtin && !p.hidden).id

test('what the team holds is connected for a local create: a gateway and a vendor alike', async () => {
  const h = await hook({ sources: { [GATEWAY]: 'team', anthropic: 'team', openai: 'workspace' }, workspaceHolds: ['openai'] })
  assert.deepEqual([...h.tree.heldProviders].sort(), ['anthropic', GATEWAY, 'openai'].sort())
  assert.deepEqual([...h.tree.teamProviders].sort(), ['anthropic', GATEWAY].sort(), 'which of them are the team’s, for its own line')
  assert.deepEqual(h.tree.held, ['api_key'], 'the team’s Claude key is a key the project can spend')
  assert.deepEqual(h.tree.payload, { modelAccess: 'api_key', anthropicKey: undefined })
  assert.equal(h.tree.delivers, true, 'the team supplies it')
  const lane = await loadTs('../src/pages/ProjectsPage/ProjectModal/aiLane.ts')
  const connected = lane.connectedVendors([], h.tree.delivers, h.tree.heldProviders)
  assert.ok(connected.has(GATEWAY) && connected.has('anthropic'))
  assert.equal(lane.accessNotice({ harnessId: GATEWAY, harnessesFailed: false, needsModel: 'It',
    missing: lane.missingLanes([GATEWAY], connected) }), 'Choose the It model that builds this project.')
})

test('my own sign-in still wins over the team’s key, and a sources read that fails costs nothing held here', async () => {
  const mine = await hook({ sources: { anthropic: 'workspace' }, workspaceHolds: ['subscription'] })
  assert.deepEqual(mine.tree.held, ['subscription'])
  assert.deepEqual(mine.tree.teamProviders, [])
  const down = await hook({ harnessesFail: true, workspaceHolds: ['openai'] })
  assert.deepEqual(down.tree.heldProviders, ['openai'])
})
