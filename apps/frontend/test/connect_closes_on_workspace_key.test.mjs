// R98: a key saved on a workspace line ("Only me") from a PROJECT's model picker is a connect the
// project can spend, so the project's own read must list it -- or the dialog never closes and the
// picker never reopens.
//
// Run: npm test -w apps/frontend
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { load, mount } from '../test-support/hook_runtime.mjs'

globalThis.window ??= globalThis
const src = p => fileURLToPath(new URL(`../src/${p}`, import.meta.url))
const registry = await load(src('providers/registry.ts'))
const catalog = await load(src('components/ModelPicker/catalog.ts'), { '../../providers/registry': registry })
const status = { anthropic_set: false, provider_keys_set: ['openai'], key_tails: {} }
const { useSavedTarget } = await load(src('components/ConnectProvider/target.ts'), {
  '../../providers/registry': registry,
  '../ModelPicker/catalog': catalog,
  '../../utils/apiError': await load(src('utils/apiError.ts')),
  '../../services/devtoolsService': { devtoolsService: { getCredentialStatus: async () => status } },
  '../../services/endpointService': { endpointService: { get: async () => ({ connected: false }) } },
})

test("a project's read lists a provider only the workspace holds", async () => {
  const h = mount(() => useSavedTarget({ projectId: 1 }, { enabled: false }))
  assert.ok((await h.tree.reload()).includes('openai'))
})

test('a server line with no status read (the create wizard) shows no "0 models · 0 pass"', async () => {
  const { text, mount: m } = await import('../test-support/hook_runtime.mjs')
  const { HeldLine } = await load(src('components/ConnectProvider/holderParts.tsx'), {
    '../../providers/registry': registry, '../../services/endpointChecks': {}, './target': { isHeld: h => h.key || h.plan || !!h.server },
  })
  const held = { key: false, tail: '', plan: false, account: '', server: '127.0.0.1:8795' }
  const line = serverStatus => text(m(HeldLine, { def: registry.providerDef('endpoint'),
    holder: { who: 'project', target: { ready: true, serverStatus }, unknown: false }, held, inUse: false }).tree)
  assert.doesNotMatch(line(undefined), /pass/)
  assert.match(line({ models: ['a'], checks: [] }), /1 model · 0 pass/)
})
