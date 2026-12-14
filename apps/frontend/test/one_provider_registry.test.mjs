/**
 * THUMB RULE: one provider registry, one "connect an AI provider" component, one way to pick a
 * provider's model — used everywhere. A new provider is one entry in the backend registry
 * (services/backend/devtools/providers.py), generated into `src/providers/registry_gen.ts`.
 *
 * Server half: services/backend/devtools/tests/test_provider_registry.py.
 *
 * Run: npm test -w apps/frontend
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, dirname, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
import { loadTs } from '../test-support/ts_bundle.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const SRC = join(here, '../src')
const ts = createRequire(import.meta.url)('typescript')
const R = await loadTs('../src/providers/registry.ts')
const read = rel => readFileSync(join(SRC, rel), 'utf8')
const IDS = new Set(R.REGISTRY.map(p => p.id))

test('the registry: every provider once, and every one offered', () => {
  assert.equal(IDS.size, R.REGISTRY.length)
  assert.deepEqual(R.PROVIDERS.map(p => p.id), ['anthropic', 'openai', 'google', 'openrouter', 'endpoint'])
  assert.deepEqual(R.PROVIDERS.map(p => p.label), ['Claude', 'OpenAI', 'Gemini', 'OpenRouter', 'My model'])
  assert.deepEqual(R.REGISTRY.filter(p => p.hidden), [])
})

test('Automatic tries a gateway after every vendor’s own Decisions API', () => {
  const order = R.PROVIDERS.filter(p => p.decides).sort((a, b) => a.decides.rank - b.decides.rank)
  assert.deepEqual(order.map(p => p.id), ['openai', 'openrouter'])
  assert.deepEqual(order.map(p => !!p.live_models), order.map(p => !!p.live_models).sort())
})

test('a personal plan is a Claude subscription or a ChatGPT sign-in, and nothing else', () => {
  const personal = R.REGISTRY.flatMap(p => p.methods.filter(m => m.personal).map(m => `${p.id}:${m.kind}`))
  assert.deepEqual(personal, ['anthropic:subscription', 'openai:chatgpt'])
})

const view = (scope, methods) => ({ scope, providers: [...IDS].map(id => ({ id, label: id, methods: methods[id] ?? ['api_key'] })) })

test('a draft (a project not yet created) is offered every provider, but no ChatGPT sign-in', () => {
  const v = view('project', { anthropic: ['api_key', 'subscription'], openai: ['api_key', 'chatgpt'], endpoint: ['server'] })
  const rows = R.scopedRows(v, { draft: true })
  // The user's own server first, then vendors by name (R585): My model, Claude, Gemini, OpenAI, OpenRouter.
  assert.deepEqual(rows.map(r => r.def.id), ['endpoint', 'anthropic', 'google', 'openai', 'openrouter'])
  assert.deepEqual(rows.find(r => r.def.id === 'openai').methods, ['api_key'])
  assert.deepEqual(rows.find(r => r.def.id === 'anthropic').methods, ['api_key', 'subscription'])
})

test('a hidden provider is never drawn, even if a server offers it', () => {
  const v = { scope: 'team', providers: [{ id: 'openrouter', label: 'OpenRouter', methods: ['api_key'] }, { id: 'google', label: 'Gemini', methods: ['api_key'] }] }
  assert.deepEqual(R.scopedRows(v).map(r => r.def.id), ['google', 'openrouter'])
  const def = R.providerDef('openrouter')  // none is hidden today: the mechanism, on one switched off
  def.hidden = true
  try { assert.deepEqual(R.scopedRows(v).map(r => r.def.id), ['google']) } finally { def.hidden = false }
})

test('the dialog opened for one provider draws that one, My model included', () => {
  const v = view('project', { endpoint: ['server'] })
  assert.deepEqual(R.scopedRows(v, { only: ['endpoint'] }).map(r => [r.def.id, r.methods]), [['endpoint', ['server']]])
})

test('a pasted key is judged by the registry, and names what it is instead', () => {
  assert.equal(R.keyRejection('anthropic', 'sk-ant-api03-AAAAAAAAAAAAAAAA'), null)
  assert.match(R.keyRejection('anthropic', 'sk-ant-oat01-AAAAAAAAAAAAAAAA'), /subscription token/)
  assert.match(R.keyRejection('openai', 'sk-ant-api03-AAAAAAAAAAAAAAAA'), /Anthropic key/)
  assert.equal(R.keyRejection('google', 'x'.repeat(40)), null)
})

// Every connect surface draws THE list, so one scope offers one set of providers everywhere.
const SURFACES = {
  'composer and every model picker (dialog)': 'components/ConnectProvider/index.tsx',
  'workspace Settings › AI providers': 'pages/DevToolsPage/WorkspaceSettings/WorkspaceProviders.tsx',
  'project Settings › AI': 'pages/DevToolsPage/AIProviders/index.tsx',
  'create wizard AI step': 'pages/ProjectsPage/ProjectModal/steps.tsx',
}

test('every connect surface is the one list', () => {
  for (const [name, rel] of Object.entries(SURFACES)) assert.match(read(rel), /<ProviderList\b/, name)
  assert.match(read('components/ConnectProvider/ProviderList.tsx'), /useProviders\(scope\)/)
  assert.match(read('components/ConnectProvider/ProviderList.tsx'), /scopedRows\(view/)
})

// The connect dialog at My model, on one line (`h`).
async function serverDialog(h) {
  const { load, mount } = await import('../test-support/hook_runtime.mjs')
  const { ConnectDialog } = await load(join(SRC, 'components/ConnectProvider/ConnectDialog.tsx'), {
    '../../providers/registry': await loadTs('../src/providers/registry.ts'), '../../utils/runnerStatus': { isAppBackendHost: () => false },
  })
  const all = t => (Array.isArray(t) ? t.flatMap(all) : t && typeof t === 'object' ? [t, ...all(t.props?.children)] : [])
  const tree = mount(ConnectDialog, { def: { id: 'endpoint', label: 'My model', methods: [{ kind: 'server' }] }, workspace: 'Acme',
    start: { who: h.who, how: 'server', replace: false }, onClose() {}, onDone() {},
    lines: [{ h: { label: '', personal: true, locked: '', stale: '', unknown: false, ...h }, ways: ['server'], server: '' }] }).tree
  return all(tree)
}

test('My model connects from the dialog: the card draws a server form for a project or workspace', async () => {
  const form = (await serverDialog({ who: 'project', server: 7, target: { scope: { projectId: 7 } } })).find(n => n.type?.name === 'ConnectForm')
  assert.equal(form.props.scope, 7)
  const ws = (await serverDialog({ who: 'mine', server: { workspaceId: 4 }, target: { scope: { workspaceId: 4 } } })).find(n => n.type?.name === 'ConnectForm')
  assert.deepEqual(ws.props.scope, { workspaceId: 4 })
  // The create wizard's line: its own fields, held until Create, never a form that stores.
  const wizard = await serverDialog({ who: 'project', server: 0, target: { scope: { local: true }, draft: true, serverFields: { type: 'MyModelFields', props: {} } } })
  assert.ok(wizard.some(n => n.type === 'MyModelFields'))
  assert.ok(!wizard.some(n => n.type?.name === 'ConnectForm'))
})

test('the agent screens connect through the same dialog', () => {
  for (const rel of ['pages/DevToolsPage/AgentsLocalTab/GetAgentsRunning.tsx', 'pages/DevToolsPage/AgentsLocalTab/AgentSetup.tsx']) {
    assert.match(read(rel), /useConnectProvider\(/, rel)
  }
})

// THE GUARD: a list, map or union naming two or more providers, written anywhere but the registry.
const walk = d => readdirSync(d).flatMap(n => { const p = join(d, n); return statSync(p).isDirectory() ? walk(p) : /\.tsx?$/.test(n) ? [p] : [] })
function providerLists(file) {
  const sf = ts.createSourceFile(file, readFileSync(file, 'utf8'), ts.ScriptTarget.Latest, true,
    file.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS)
  const word = n => (n && (ts.isStringLiteral(n) || ts.isNoSubstitutionTemplateLiteral(n) || ts.isIdentifier(n)) ? n.text : null)
  const found = []
  const visit = node => {
    let items = null
    if (ts.isArrayLiteralExpression(node)) items = node.elements.map(word)
    else if (ts.isObjectLiteralExpression(node)) items = node.properties.flatMap(p => [word(p.name), ts.isPropertyAssignment(p) ? word(p.initializer) : null])
    else if (ts.isUnionTypeNode(node)) items = node.types.map(t => (ts.isLiteralTypeNode(t) ? word(t.literal) : null))
    const hits = new Set((items ?? []).filter(x => IDS.has(x)))
    if (hits.size >= 2) found.push(`${relative(SRC, file)}:${sf.getLineAndCharacterOfPosition(node.getStart()).line + 1} ${[...hits]}`)
    ts.forEachChild(node, visit)
  }
  visit(sf)
  return found
}

test('no provider list is written outside the registry', () => {
  const found = walk(SRC).filter(f => !relative(SRC, f).startsWith('providers/')).flatMap(providerLists)
  assert.deepEqual(found, [], 'read these from src/providers/registry.ts')
})

test('the guard fires on a hand-rolled list', () => {
  const sample = join(SRC, 'providers/registry_gen.ts')
  assert.ok(providerLists(sample).length > 0)
})

test('an agent’s Model connects in place through the dialog, then reloads its models', () => {
  const form = read('pages/DevToolsPage/AgentsLocalTab/Inspector/ModelSection.tsx')
  assert.match(form, /useConnectProvider\(/)
  assert.match(form, /connect\.connectAny\(\)/)
  assert.match(form, /\{connect\.dialog\}/)
  assert.doesNotMatch(form, /Connect one in Settings/)
  assert.match(form, />Refresh</, 'the model list keeps a Refresh')
  const models = read('pages/DevToolsPage/AgentsLocalTab/agentModels.ts')
  assert.match(models, /void fresh\(key, load\)/)
  assert.match(models, /\}, \[key, reload, enabled\]\)/, 'a bumped reload asks the server again')
})

test('How to run connects through the dialog for its project, not by going to Settings', () => {
  const tab = read('pages/DevToolsPage/HowToRunTab/index.tsx')
  assert.match(tab, /useConnectProvider\(\{ projectId/)
  assert.match(tab, /connect\.connectAny\(\)/)
  assert.match(tab, /\{connect\.dialog\}/)
  assert.doesNotMatch(read('pages/DevToolsPage/capabilityPanels.tsx'), /onConnectClaude/)
})

test('the server form words where its key is kept by scope', async () => {
  const { keyHome } = await loadTs('../src/components/ConnectProvider/server/endpointState.ts')
  assert.equal(keyHome(7, true), 'for this project')
  assert.equal(keyHome({ workspaceId: 4 }, true), 'on this computer, for your work here')
  assert.equal(keyHome({ workspaceId: 4 }, false), 'on the Varic server for the team')
  assert.equal(keyHome({ team: 9 }, true), 'on the Varic server for the team', 'the team’s server, typed in the app, is the team’s')
  // The dialog hands the form the sentence for ITS line's scope.
  const form = (await serverDialog({ who: 'project', server: 7, target: { scope: { projectId: 7 } } })).find(n => n.type?.name === 'ConnectForm')
  assert.equal(form.props.keyNote, 'for this project')
})
