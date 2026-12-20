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

async function hook({ workspaceHolds = [], sources = {} } = {}) {
  const devtoolsService = {
    getModelAccessOptions: () => Promise.resolve({ subscription_available: true }),
    listWorkspaces: () => Promise.resolve([ws]),
    getWorkspaceKeys: () => Promise.resolve({ keys: workspaceHolds.map(provider => ({ provider })) }),
    listHarnesses: () => Promise.resolve({ harnesses: [], key_sources: sources }),
  }
  const [connections, providers, claudeAccess, activeWorkspace] = await Promise.all([
    load(src('hooks/useProviderConnections.ts')),
    loadTs('../src/components/ProviderConnections/providers.ts'),
    loadTs('../src/components/ClaudeAccess/claudeAccess.ts'),
    loadTs('../src/utils/activeWorkspace.ts'),
  ])
  const { useCreateClaudeAccess } = await load(src('pages/ProjectsPage/ProjectModal/claudeChoice.ts'), {
    '../../../hooks/useProviderConnections': connections,
    '../../../components/ProviderConnections': providers,
    '../../../components/ClaudeAccess/claudeAccess': claudeAccess,
    '../../../utils/activeWorkspace': activeWorkspace,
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

// A workspace spends its own keys: what another workspace holds is never read as connected here.
test('only the workspace\'s own keys are held: nothing is read from another workspace', async () => {
  const h = await hook({ sources: { anthropic: 'team', openai: 'workspace' }, workspaceHolds: ['openai'] })
  assert.deepEqual(h.tree.heldProviders, ['openai'])
  assert.deepEqual(h.tree.held, [])
  assert.equal('teamProviders' in h.tree, false)
})
