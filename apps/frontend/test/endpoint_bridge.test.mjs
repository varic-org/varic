// "Your server": the four endpoint routes, and who reaches them.
//
// ONE LANE. Every project's server is saved, read and removed over HTTP — the backend
// holds the key, hosted and inside the desktop app alike — so nothing here reads the Electron
// bridge and nothing routes on the project id.
//
// The service is EXECUTED, not grepped — its axios import is swapped for a recorder. What
// only a component can do is asserted on the source, which is as far as a repo with no
// component test runner goes.
//
// Run: npm test -w apps/frontend

import { bundleTo, loadTs } from '../test-support/ts_bundle.mjs'
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const read = (rel) => readFileSync(join(here, rel), 'utf8')
const { transformSync } = createRequire(import.meta.url)('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'endpoint-bridge-test-'))

const load = async (src, name, edit = (s) => s) => {
  const file = join(outDir, name)
  writeFileSync(file, transformSync(edit(read(src)), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

/** The team's lane (`./teamService`, the shell): records what it is asked, run ids unprefixed. */
const TEAM = `
const teamService = {
  serverNow: async () => { sent.push({ team: 'get' }); return { connected: true, host: 'https://llm.acme.com' } },
  saveServer: async (ws, p) => { sent.push({ team: 'save', ws, p }); return { connected: true } },
  removeServer: async (ws) => { sent.push({ team: 'remove', ws }); return {} },
  startChecks: async (ws, p, stored) => { sent.push({ team: 'start', ws, stored }); return 'r9' },
  run: async (id, after) => { sent.push({ team: 'run', id, after }); return { run_id: id, state: 'running' } },
  stop: async (ws, id) => { sent.push({ team: 'stop', ws, id }); return { run_id: id, state: 'cancelled' } },
}
`

/** The recorder standing in for `./axios`. Everything else is the real module. */
const HARNESS = `
const api = {
  get: (url, config) => { sent.push({ method: 'get', url, config }); return Promise.resolve({ data: {} }) },
  put: (url, body, config) => { sent.push({ method: 'put', url, body, config }); return Promise.resolve({ data: {} }) },
  post: (url, body, config) => { sent.push({ method: 'post', url, body, config }); return Promise.resolve({ data: {} }) },
  delete: (url, config) => { sent.push({ method: 'delete', url, config }); return Promise.resolve({ data: {} }) },
}
`
const { endpointService, sent } = await load(
  '../src/services/endpointService.ts',
  'endpointService.mjs',
  (src) => 'export const sent = []\n' + src
    .replace("import api from './axios'", HARNESS)
    .replace("import { teamService } from './teamService'", TEAM)
    .replace(/^export \* from '\.\/endpointTypes'$/m, '')
    .replace(/^import type \{[\s\S]*?\} from '\.\/endpointTypes'$/m, ''),
)
const { statusToView } = await load(
  '../src/components/ConnectProvider/server/endpointState.ts',
  'endpointState.mjs',
  (src) => src.replace(/^import type \{[\s\S]*?\} from '[^']*endpointTypes'$/m, ''),
)

const IN = { base_url: 'http://192.168.1.50:8000/v1', token: 'sk-users-own-key' }

// ── a plane that answers the OLD shape ────────────────────────────────────────────

test('a response missing embedding_models yields an array, not undefined', async (t) => {
  t.after(() => { sent.length = 0 })
  // `as EndpointStatus` is a claim tsc believes and nothing checks. The two surfaces this
  // field feeds call `.includes()` on it unconditionally, in RENDER, in an app with no error
  // boundary anywhere — so one stale field is a blank app, not a broken tab. The cloud ships
  // this SPA and Django separately with nothing ordering the two, which is the case this pins.
  const status = await endpointService.get(7)
  assert.deepEqual(status.embedding_models, [], 'the HTTP lane must floor the field')
  // Same floor, same reason, for the tool answer: '' is what 'unknown' means, so a plane
  // serving the older shape warns about nothing and blocks nothing.
  assert.equal(status.tool_support, '', 'the HTTP lane must floor tool_support')
  // And the consumer really survives it — the throw was in statusToView's output, one level on.
  const view = statusToView(status)
  assert.doesNotThrow(() => view.kind === 'connected' && view.embeddingModels.includes('x'))
})

// ── one lane ─────────────────────────────────────────────────────────────────────

const HOSTS = {
  'hosted web': {},
  'cloud window': { varicCloudWindow: true },
  'desktop app': { varic: { backend: 'django' }, __VARIC_API_BASE__: '', __VARIC_FIXED_USER__: true },
}

for (const [name, win] of Object.entries(HOSTS)) {
  test(`${name}: save and disconnect are the HTTP calls, whatever the id`, async (t) => {
    t.after(() => { sent.length = 0; delete globalThis.window })
    globalThis.window = win
    for (const id of [4, 999_999, 1_000_000, 1_000_007]) {
      sent.length = 0
      await endpointService.save(id, { ...IN, model: 'qwen3' })
      await endpointService.disconnect(id)
      assert.deepEqual(sent.map(c => [c.method, c.url]), [
        ['put', `/api/devtools/projects/${id}/endpoint/`],
        ['delete', `/api/devtools/projects/${id}/endpoint/`],
      ])
      // The payload goes whole, the typed model name included.
      assert.deepEqual(sent[0].body, { ...IN, model: 'qwen3' })
    }
  })
}

test('the service never reads the bridge, and holds no key warning', () => {
  const SRC = read('../src/services/endpointService.ts')
  assert.doesNotMatch(SRC, /window\.varic|keyWarning|canPersistKey|runnerStatus/)
  assert.doesNotMatch(read('../src/components/ConnectProvider/server/ConnectedServer.tsx'), /keyWarning/)
})

test('the client outlasts the server on get, save and disconnect', async (t) => {
  // An INEQUALITY against the number it must beat: the server's whole-conversation budget
  // for probing the user's server (serverprobe.TOTAL_BUDGET_S). A client that expires first
  // reports a failure for a save that has already landed, and the DELETE is the one that
  // cannot be retried away: Django commits the disconnect, axios aborts, and the connected
  // view keeps saying a key is stored for a key that is gone.
  t.after(() => { sent.length = 0; delete globalThis.window })
  const SERVER_BUDGET_MS = 600_000
  globalThis.window = {}
  await endpointService.get(7)
  await endpointService.save(7, IN)
  await endpointService.disconnect(7)
  assert.deepEqual(sent.map(c => c.method), ['get', 'put', 'delete'])
  for (const call of sent) {
    assert.ok(call.config?.timeout > SERVER_BUDGET_MS,
      `${call.method} ${call.url} gives up at ${call.config?.timeout}ms, before the server does`)
  }
})

test('the team’s server goes through the shell, and its runs come back to it — never a project 0', async () => {
  // Settings › AI providers, "Everyone in <workspace>" on the desktop app: the team's My model is
  // read, saved, tested and stopped on the Varic server through the shell, not the local backend.
  sent.length = 0
  const TEAM = { team: 9 }
  assert.equal((await endpointService.get(TEAM)).host, 'https://llm.acme.com')
  const run = await endpointService.startChecks(TEAM, { base_url: 'https://llm.acme.com', token: '' }, true)
  assert.equal(run, 'team:9:r9', 'the run id says where it lives, and whose')
  assert.equal((await endpointService.checks(run, 3)).run_id, 'team:9:r9')
  await endpointService.cancelChecks(run)
  await endpointService.save(TEAM, { base_url: 'https://llm.acme.com', token: '', check_run_id: run })
  await endpointService.disconnect(TEAM)
  assert.deepEqual(sent.filter(c => 'ws' in c).map(c => c.ws), [9, 9, 9, 9], 'every change names the workspace the card drew')
  assert.deepEqual(sent.map(c => c.team), ['get', 'start', 'run', 'stop', 'save', 'remove'], 'nothing went to the local backend')
  assert.equal(sent.find(c => c.team === 'run').id, 'r9')
  assert.equal(sent.find(c => c.team === 'save').p.check_run_id, 'r9', 'the save adopts the server’s own run id')
  const SERVICE = read('../src/services/endpointService.ts')
  assert.match(SERVICE, /\/api\/devtools\/workspaces\/\$\{scope\.workspaceId\}\/endpoint\//)
  assert.doesNotMatch(read('../src/pages/DevToolsPage/capabilityPanels.tsx'), /ModelsTab|\?\? 0/)
})

// The pane, RUN: what it asks, what it says, and what it hands the form (behaviour, not source).
const { load: loadTsx, mount, all, walk, text } = await import('../test-support/hook_runtime.mjs')
async function pane(projectIsLocal, where) {
  const asked = []
  const { default: ServerPane } = await loadTsx(fileURLToPath(new URL('../src/components/ConnectProvider/server/ServerPane.tsx', import.meta.url)), {
    '../../../services/endpointService': { endpointService: { get: async scope => { asked.push(scope); return { connected: false } } } },
    './endpointState': { keyHome: (scope, onApp) => (typeof scope === 'number' ? 'for this project' : onApp ? 'on this computer' : 'on the Varic server'),
      statusToView: s => (s?.connected ? { kind: 'connected' } : { kind: 'disconnected' }) },
  })
  const h = mount(ServerPane, { ...where, projectIsLocal })
  await h.settle()
  return { h, asked }
}

test('the pane asks for every project’s server at once, and never for project 0', async () => {
  const { asked } = await pane(false, { projectId: 7 })
  assert.deepEqual(asked, [7], 'no gate: the live pane for every project')
  const ws = await pane(true, { projectId: null, workspaceId: 4 })
  assert.deepEqual(ws.asked, [{ workspaceId: 4 }])
})

test('the empty state and the address example follow the PROJECT; the form gets a sentence, not the fact', async () => {
  for (const [local, example, words] of [[true, /internal/, /on your network/], [false, /^https:\/\/llm\./, /https address/]]) {
    const { h } = await pane(local, { projectId: 7 })
    all(h.tree, 'AddFoot')[0].props.onClick()
    const tree = h.flush()
    assert.match(text(tree), words)
    const form = [...walk(tree)].find(n => n.type?.name === 'ConnectForm')
    assert.match(form.props.urlPlaceholder, example)
    assert.equal(form.props.keyNote, 'for this project')
    assert.equal('projectIsLocal' in form.props, false, 'the plane fact never reaches a write lane')
  }
})

