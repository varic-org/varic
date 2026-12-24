// The wizard's answer to "Use this AI for" reaches Create (R616): `useProjectModalState` hands
// onSubmit 'workspace' plus the workspace it NAMED once the draft holds an AI, and 'project'
// with nothing held — so a create with no AI of its own never chooses the workspace's AI.
// The real hook runs here, driven the way the wizard drives it.
//
// Run: node --test apps/frontend/test/create_ai_scope_route.test.mjs

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { load, mount } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

globalThis.window ??= globalThis
delete window.varic // the web: every project is a cloud one

const src = (rel) => fileURLToPath(new URL(`../src/${rel}`, import.meta.url))
const acme = { id: 9, name: 'Acme', status: 'active', is_active: true, model: '' }
const OPENAI = 'sk-proj-0123456789abcdef0123456789abcdef'

async function wizard() {
  const devtoolsService = {
    listModels: () => Promise.resolve({ models: [{ id: 'gpt-6.1-terra', name: 'Terra', provider: 'openai', tier: 'mid' }] }),
    getModelAccessOptions: () => Promise.resolve({ subscription_available: false }),
    listWorkspaces: () => Promise.resolve([acme]),
    getWorkspaceKeys: () => Promise.resolve({ keys: [] }),
  }
  const [connections, providers, registry, claudeAccess, activeWorkspace, appEnv, apiError, modelCatalog, gateway] = await Promise.all([
    load(src('hooks/useProviderConnections.ts')),
    loadTs('../src/components/ProviderConnections/providers.ts'),
    loadTs('../src/providers/registry.ts'),
    loadTs('../src/components/ClaudeAccess/claudeAccess.ts'),
    loadTs('../src/utils/activeWorkspace.ts'),
    loadTs('../src/utils/appEnv.ts'),
    loadTs('../src/utils/apiError.ts'),
    loadTs('../src/components/modelCatalog.ts'),
    loadTs('../src/components/ModelPicker/gateway.ts'),
  ])
  const { useProjectModalState } = await load(src('pages/ProjectsPage/ProjectModal/state.tsx'), {
    '../../../hooks/useProviderConnections': connections,
    '../../../components/ProviderConnections': providers,
    '../../../providers/registry': registry,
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
    '../../../components/ModelPicker/gateway': gateway,
  })
  const submitted = []
  const onSubmit = (...args) => { submitted.push(args); return Promise.resolve({ ok: true }) }
  const h = mount(useProjectModalState, { isOpen: true, onClose() {}, onSubmit })
  await h.settle()
  h.tree.setName('demo'); h.tree.setAiChoice('openai'); h.tree.setAiTouched(true); h.flush()
  return { h, submitted }
}

const paste = async (h) => {
  h.tree.conn.add('openai'); h.flush()
  h.tree.conn.tokenChange('openai', OPENAI); h.flush()
  h.tree.conn.saveToken('openai'); await h.settle()
}
const create = async (h, submitted) => {
  h.tree.handleSubmit(); await h.settle()
  assert.equal(submitted.length, 1, 'Create reached onSubmit')
  const args = submitted[0]
  return { providerKeys: args[8], aiScope: args[12], workspaceId: args[13] }
}

test('a pasted key and the default answer: the workspace the wizard named', async () => {
  const { h, submitted } = await wizard()
  await paste(h)
  assert.equal(h.tree.holdsAi, true)
  assert.deepEqual(await create(h, submitted), { providerKeys: { openai: OPENAI }, aiScope: 'workspace', workspaceId: 9 })
})

test('"This project only": the project, and no workspace named', async () => {
  const { h, submitted } = await wizard()
  await paste(h)
  h.tree.setAiScope('project'); h.flush()
  assert.deepEqual(await create(h, submitted), { providerKeys: { openai: OPENAI }, aiScope: 'project', workspaceId: undefined })
})

test('nothing held: the project, whatever the radio says — no workspace AI is chosen on nothing', async () => {
  const { h, submitted } = await wizard()
  assert.equal(h.tree.holdsAi, false)
  assert.equal(h.tree.aiScope, 'workspace')
  const sent = await create(h, submitted)
  assert.equal(sent.aiScope, 'project')
  assert.equal(sent.workspaceId, undefined)
})
