// An AI connected while creating a project is the workspace's by default; "This project only"
// keeps it on the project (R616). Three claims:
//
//   1. The question is asked only once the draft holds an AI, and it starts on the workspace.
//   2. The helper line says where each answer stores it, by plane and by workspace name.
//   3. The post-create writes go to the workspace the project was created in on 'workspace' (the
//      keys in ONE write) and to the project's on 'project' — and only what the workspace
//      refused falls back to the project, said as a caveat.
//
// Run: node --test apps/frontend/test/create_ai_scope.test.mjs

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { load, mount, text, walk } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

globalThis.window ??= globalThis
const MODAL = fileURLToPath(new URL('../src/pages/ProjectsPage/ProjectModal/', import.meta.url))
const PAGE = fileURLToPath(new URL('../src/pages/ProjectsPage/', import.meta.url))

const S = await loadTs('../src/pages/ProjectsPage/ProjectModal/aiScope.ts')
const none = { api_key: false, subscription: false }

test('the question is asked only once the draft holds an AI of its own', () => {
  assert.equal(S.draftHoldsAi({ keys: false, claudeOwn: none, server: false }), false)
  assert.equal(S.draftHoldsAi({ keys: true, claudeOwn: none, server: false }), true)
  assert.equal(S.draftHoldsAi({ keys: false, claudeOwn: { ...none, api_key: true }, server: false }), true)
  assert.equal(S.draftHoldsAi({ keys: false, claudeOwn: { ...none, subscription: true }, server: false }), true)
  assert.equal(S.draftHoldsAi({ keys: false, claudeOwn: none, server: true }), true)
})

test('it starts on the whole workspace, and the two answers are named', () => {
  assert.equal(S.AI_SCOPE_DEFAULT, 'workspace')
  assert.deepEqual(S.AI_SCOPE_OPTIONS.map(o => o.value), ['workspace', 'project'])
  assert.deepEqual(S.AI_SCOPE_OPTIONS.map(o => o.label), ['The whole workspace', 'This project only'])
  assert.equal(S.AI_SCOPE_LABEL, 'Use this AI for')
})

test('the helper line says where each answer stores it, by plane', () => {
  assert.equal(S.aiScopeHelper('workspace', false, 'Acme'), 'Stored just for you, on this computer.')
  assert.equal(S.aiScopeHelper('workspace', true, 'Acme'), 'Stored on the Varic server for the Acme team.')
  assert.equal(S.aiScopeHelper('workspace', true, ''), 'Stored on the Varic server for your team.')
  assert.match(S.aiScopeHelper('project', true, 'Acme'), /Only this project uses it/)
  // Word for word what Project Settings › AI says of the same choice.
  const settings = readFileSync(fileURLToPath(new URL('../src/pages/DevToolsPage/SettingsTab/ProjectAISection.tsx', import.meta.url)), 'utf8')
  for (const cloud of [false, true]) assert.ok(settings.includes(`'${S.aiScopeHelper('project', cloud, 'Acme')}'`), String(cloud))
})

test('the field draws both radios, the chosen one checked, under the group label', async () => {
  const { AiScopeField } = await load(`${MODAL}AiScopeField.tsx`)
  const tree = mount(AiScopeField, { value: 'workspace', onChange: () => {}, isCloudFlow: true, workspaceName: 'Acme', disabled: false }).tree
  const radios = [...walk(tree)].filter(n => n.props.name === 'create-ai-scope')
  assert.deepEqual(radios.map(r => [r.props.value, r.props.checked]), [['workspace', true], ['project', false]])
  assert.equal(tree.props.label, 'Use this AI for')
  assert.match(tree.props.helperText, /for the Acme team/)
  assert.match(text(tree), /The whole workspace/)
})

// ── the writes ────────────────────────────────────────────────────────────────

const ws = { id: 9, name: 'Acme', slug: 'acme', role: 'owner', status: 'active', member_count: 1, discoverable: false, is_active: true, harness_id: null }
const other = { ...ws, id: 4, name: 'Personal', is_active: false }
const myModel = { base_url: 'http://gpu.local:8000', token: 't', model: 'qwen', check_run_id: 'run-1' }

async function extras(fail = {}, workspaces = [ws, other]) {
  const calls = []
  const call = (name) => (...args) => { calls.push([name, ...args]); return name in fail ? Promise.reject(fail[name]) : Promise.resolve(fail.result ?? {}) }
  const devtoolsService = {
    listWorkspaces: () => Promise.resolve([...workspaces]),
    saveWorkspaceKeys: call('saveWorkspaceKeys'), putCredentials: call('putCredentials'),
    setDefaultHarness: call('setDefaultHarness'), updateAppEnv: call('updateAppEnv'),
    // No harness of the person's own to share: a refusal stays a refusal (`create_gateway_ai.test.mjs`).
    listHarnesses: () => Promise.resolve({ harnesses: [] }),
  }
  const endpointService = { save: call('endpoint.save') }
  const [routeCaveat, apiError] = await Promise.all([loadTs('../src/utils/routeCaveat.ts'), loadTs('../src/utils/apiError.ts')])
  const X = await load(`${PAGE}createExtras.ts`, {
    '../../services/devtoolsService': { devtoolsService },
    '../../services/endpointService': { endpointService },
    '../../utils/routeCaveat': routeCaveat,
    '../../utils/apiError': apiError,
  })
  return { X, calls }
}
const refusal = (detail) => ({ response: { data: { detail } } })
const named = (calls, name) => calls.filter(([n]) => n === name)

test("'workspace' writes the keys in ONE write, Claude and the server to the workspace, never the project", async () => {
  const { X, calls } = await extras()
  const caveat = await X.storeCreateExtras(7, { providerKeys: { openai: 'sk-o', google: 'g' }, anthropicKey: 'sk-ant', oauthToken: 'sk-ant-oat01-x', myModel, harnessId: 'h1' }, 'workspace', 9)
  assert.equal(caveat, null)
  assert.deepEqual(calls, [
    ['saveWorkspaceKeys', 9, { openai: 'sk-o', google: 'g', anthropic: 'sk-ant', subscription: 'sk-ant-oat01-x' }],
    ['endpoint.save', { workspaceId: 9 }, myModel],
    ['setDefaultHarness', 9, 'h1'],
  ])
})

test('the writes go to the workspace the project was created in, not the active one', async () => {
  const { X, calls } = await extras()
  await X.storeCreateExtras(7, { providerKeys: { openai: 'sk-o' } }, 'workspace', 4)
  assert.deepEqual(named(calls, 'saveWorkspaceKeys'), [['saveWorkspaceKeys', 4, { openai: 'sk-o' }]])
})

test('a workspace that already chose its AI keeps that choice', async () => {
  const { X, calls } = await extras({}, [{ ...ws, harness_id: 'claude' }])
  await X.storeCreateExtras(7, { providerKeys: { openai: 'sk-o' }, harnessId: 'h1' }, 'workspace', 9)
  assert.deepEqual(named(calls, 'setDefaultHarness'), [])
})

test('a harness of the person’s own the workspace refuses is no caveat when the connect already chose the team’s', async () => {
  // The Varic server never runs everyone's work on one person's harness: the connect itself
  // made the team's on what was connected (`harness/autopick.py`), so nothing is missing.
  const rows = [ws]
  const { X, calls } = await extras({ setDefaultHarness: refusal('Make it a team harness to use it for everyone.') }, rows)
  const mine = { myModel, harnessId: 'my-own' }
  const first = X.storeCreateExtras(7, mine, 'workspace', 9)
  rows[0] = { ...ws, harness_id: 'the-teams' } // what the save of the server chose, read after the refusal
  assert.equal(await first, null)
  assert.deepEqual(named(calls, 'setDefaultHarness'), [['setDefaultHarness', 9, 'my-own']])
  rows[0] = ws
  const caveat = await X.storeCreateExtras(7, mine, 'workspace', 9)
  assert.match(caveat.parts.join(' '), /Make it a team harness/, 'still none chosen: said')
})

test("'project' is today's path: the project's own keys and server, and no workspace read", async () => {
  const { X, calls } = await extras()
  const caveat = await X.storeCreateExtras(7, { appEnv: { A: '1' }, providerKeys: { openai: 'sk-o' }, myModel })
  assert.equal(caveat, null)
  assert.deepEqual(calls, [
    ['updateAppEnv', 7, { A: '1' }, []],
    ['putCredentials', 7, { provider_keys: { openai: 'sk-o' } }],
    ['endpoint.save', 7, myModel],
  ])
})

test('refused keys fall back to the project, said; the server the workspace took stays there', async () => {
  const { X, calls } = await extras({ saveWorkspaceKeys: refusal('Google refused that key.') })
  const caveat = await X.storeCreateExtras(7, { providerKeys: { openai: 'sk-o', google: 'bad' }, anthropicKey: 'sk-ant', myModel, harnessId: 'h1' }, 'workspace', 9)
  assert.deepEqual(caveat.parts, ['Saved for this project only — the workspace write failed: Google refused that key.'])
  assert.deepEqual(caveat.doors, ['providers'])
  assert.deepEqual(named(calls, 'putCredentials'), [
    ['putCredentials', 7, { provider_keys: { openai: 'sk-o', google: 'bad' } }],
    ['putCredentials', 7, { anthropic_key: 'sk-ant' }],
  ])
  assert.deepEqual(named(calls, 'endpoint.save'), [['endpoint.save', { workspaceId: 9 }, myModel]], 'the server is not copied onto the project')
  assert.deepEqual(named(calls, 'setDefaultHarness'), [], 'no workspace AI is chosen on keys it does not hold')
})

test('a refused server falls back alone; keys the workspace took are never copied onto the project', async () => {
  const { X, calls } = await extras({ 'endpoint.save': refusal('That check run expired.') })
  const caveat = await X.storeCreateExtras(7, { providerKeys: { openai: 'sk-o' }, myModel, harnessId: 'h1' }, 'workspace', 9)
  assert.match(caveat.parts[0], /^Saved for this project only — the workspace write failed: That check run expired\./)
  assert.deepEqual(named(calls, 'putCredentials'), [], 'the landed key stays the workspace\'s alone')
  assert.deepEqual(named(calls, 'endpoint.save').map(c => c[1]), [{ workspaceId: 9 }, 7])
})

test('a Claude sign-in the shell could not keep for the workspace chooses no workspace AI', async () => {
  const { X, calls } = await extras()
  await X.storeCreateExtras(7, { harnessId: 'claude', claudeLost: true }, 'workspace', 9)
  assert.deepEqual(named(calls, 'setDefaultHarness'), [])
})

test('a workspace scope with no workspace to write to lands on the project, said', async () => {
  for (const homeId of [null, 55]) {
    const { X } = await extras()
    const caveat = await X.storeCreateExtras(7, { providerKeys: { openai: 'sk-o' } }, 'workspace', homeId)
    assert.match(caveat.parts[0], /the workspace write failed: no workspace is active/)
  }
})

test('the card badge names where Create will store it: the scope chosen, not always "This project only"', async () => {
  const { draftHolder } = await load(fileURLToPath(new URL('../src/components/ConnectProvider/holders.ts', import.meta.url)))
  const t = {}
  assert.equal(draftHolder(t, true, true).shown, 'mine')
  assert.equal(draftHolder(t, false, true).shown, 'team')
  assert.equal(draftHolder(t, true, false).shown, 'project')
  assert.equal(draftHolder(t, true, true).who, 'project')
})
