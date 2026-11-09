// The desktop app: its backend keeps every project secret itself, over HTTP, and the shell
// has no channel to seal one. So "your server" and a GitHub link are plain HTTP calls there,
// exactly as on the hosted web.
//
// The services are EXECUTED with their axios import swapped for a recorder.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'app-backend-host-test-'))
const define = { 'import.meta.env.VITE_VARIC_WEB_OPERATOR': 'undefined' }

const load = async (src, name, edit = (s) => s) => {
  const file = join(outDir, name)
  writeFileSync(file, transformSync(edit(readFileSync(join(here, src), 'utf8')), { loader: 'ts', format: 'esm', define }).code)
  return import(file)
}

const HARNESS = `
const hit = (method) => (url, body) => { sent.push({ method, url, body }); return Promise.resolve({ data: { repo: 'acme/site' } }) }
const api = { get: hit('get'), put: hit('put'), post: hit('post'), delete: hit('delete') }
`
const withRecorder = (src) => 'export const sent = []\n' + src
  .replace("import api from './axios'", HARNESS)
  .replace("import { teamService } from './teamService'", 'const teamService = {}')
  .replace("from '../utils/runnerStatus'", "from './runnerStatus.mjs'")
  .replace(/^export \* from '\.\/\w+Types'$/m, '')
  .replace(/^import type \{[\s\S]*?\} from '\.\/\w+Types'$/m, '')

const { isAppBackendHost } = await load('../src/utils/runnerStatus.ts', 'runnerStatus.mjs')
const endpoint = await load('../src/services/endpointService.ts', 'endpointService.mjs', withRecorder)
const github = await load('../src/services/githubService.ts', 'githubService.mjs', withRecorder)

/** Install a window for one test. `varic` is the bridge the shell exposes (or none). */
function host(t, props) {
  globalThis.window = props
  t.after(() => { delete globalThis.window; endpoint.sent.length = 0; github.sent.length = 0 })
}
const APP_BACKEND = { varic: { backend: 'django' }, __VARIC_API_BASE__: '', __VARIC_FIXED_USER__: true }
const IN = { base_url: 'http://127.0.0.1:8000/v1', token: 'sk-FAKE-users-own-key' }

test('the host fact: said by the shell, or by the page the backend served', (t) => {
  host(t, { varic: { backend: 'django' } })
  assert.equal(isAppBackendHost(), true)
  globalThis.window = { __VARIC_FIXED_USER__: true }
  assert.equal(isAppBackendHost(), true)
  globalThis.window = {}
  assert.equal(isAppBackendHost(), false)
  globalThis.window = { varicCloudWindow: true }
  assert.equal(isAppBackendHost(), false, 'the cloud window is the hosted web')
})

test('"your server" is saved and removed over HTTP, on the desktop and on the web alike', async (t) => {
  host(t, APP_BACKEND)
  await endpoint.endpointService.save(4, IN)
  await endpoint.endpointService.disconnect(4)
  assert.deepEqual(endpoint.sent.map(c => [c.method, c.url]), [
    ['put', '/api/devtools/projects/4/endpoint/'],
    ['delete', '/api/devtools/projects/4/endpoint/'],
  ])
  assert.deepEqual(endpoint.sent[0].body, IN)
  // A hosted id of any size takes the same lane: nothing routes on the number.
  globalThis.window = {}
  endpoint.sent.length = 0
  await endpoint.endpointService.save(1_000_007, IN)
  assert.deepEqual(endpoint.sent.map(c => [c.method, c.url]), [['put', '/api/devtools/projects/1000007/endpoint/']])
  assert.equal(readFileSync(join(here, '../src/services/endpointService.ts'), 'utf8').includes('window.varic'), false)
})

test('a GitHub link is the one HTTP call', async (t) => {
  host(t, APP_BACKEND)
  await github.githubService.linkRepo(4, 'acme/site')
  assert.deepEqual(github.sent, [{
    method: 'post', url: '/api/agent/workflow/github/link-repo/',
    body: { project_id: 4, full_name: 'acme/site' },
  }])
})

// ── the extension, for a project on this computer ─────────────────────────────────
// Deferred there (owner decision, 2026-10-06): the extension reaches cloud projects only.
// What only a component can do is asserted on the source — this repo has no component test runner — and
// was seen in a browser against the desktop-profile backend when it was written.

const source = (rel) => readFileSync(join(here, rel), 'utf8')

test('Settings › Site origins says one sentence there and mounts no bridge pane', () => {
  const tab = source('../src/pages/DevToolsPage/SettingsTab/index.tsx')
  const branch = tab.slice(tab.indexOf("section === 'siteorigins'\n"))
  assert.ok(branch.startsWith("section === 'siteorigins'\n          ? (isLocal\n"),
    'a local project is decided first, before the origins pane is chosen')
  const sentence = branch.indexOf('The browser extension works on cloud projects.')
  assert.ok(sentence !== -1 && sentence < branch.indexOf('<SiteOriginsSection'),
    'the sentence must be what that case renders, ahead of the pane with the controls')
  assert.equal(tab.includes('ExtensionBridgeSection'), false)
})

test('the built-in "Extension builds" workflow is not listed there', () => {
  const tab = source('../src/pages/DevToolsPage/WorkflowsTab/index.tsx')
  assert.match(tab, /isLocal \? ds\.filter\(d => !isPointerDef\(d\)\) : ds/)
  assert.equal(tab.includes('getExtensionBridge'), false)
})
