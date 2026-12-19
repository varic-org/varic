// R562: integrations connect ONCE per workspace. The workspace rail's Integrations is the real
// Integrations page (it rendered a "not available yet" notice), a chat with no project lists the
// workspace's connections, and Slack in the agent forms asks for the workspace's connection
// instead of /projects/0/.
//
// connectionService.ts and agentsTriggerService.ts are transpiled and RUN against a recording
// fake of the axios instance. The React wiring has no component runner here (rulebook: vitest
// is apps/extension only), so it is held by SOURCE-TEXT assertions.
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
const SRC = join(here, '../src')
const read = (rel) => readFileSync(join(SRC, rel), 'utf8')
const ts = (code) => transformSync(code, { loader: 'ts', format: 'esm' }).code

const out = mkdtempSync(join(tmpdir(), 'ws-integrations-'))
const typesFile = join(out, 'chatTypes.mjs')
writeFileSync(typesFile, ts(read('services/devtoolsService/chatTypes.ts')))
const load = (rel, name) => {
  const file = join(out, name)
  writeFileSync(file, ts(read(rel))
    .replace(/import api from ['"]\.\/axios['"];?/, 'const api = globalThis.__fakeApi;')
    .replace(/export \* from ['"]\.\/connectionTypes['"];?/, '')
    .replace(/from ['"]\.\/devtoolsService\/chatTypes['"]/, `from ${JSON.stringify(typesFile)}`))
  return import(file)
}

const calls = []
const record = (method) => (url, ...rest) => {
  const config = method === 'get' || method === 'delete' ? rest[0] : rest[1]
  calls.push({ method, url, params: config?.params ?? {}, body: method === 'get' ? undefined : rest[0] })
  return Promise.resolve({ data: { url: 'https://slack.com/oauth' } })
}
globalThis.__fakeApi = { get: record('get'), post: record('post'), put: record('put'), delete: record('delete') }

const { connectionService } = await load('services/connectionService.ts', 'connectionService.mjs')
const { agentsTriggerService } = await load('services/agentsTriggerService.ts', 'agentsTriggerService.mjs')
const last = () => calls[calls.length - 1]

test('connections are listed for the workspace by its id, and for a project by the project’s', async () => {
  await connectionService.list({ workspaceId: 4 }, 'slack')
  assert.deepEqual(last().params, { workspace_id: 4, integration: 'slack' })
  await connectionService.list(9)
  assert.deepEqual(last().params, { project_id: 9 })
})

test('Add to Slack starts for the workspace', async () => {
  await connectionService.slackOAuthStart({ workspaceId: 4 })
  assert.equal(last().url, '/api/agent/workflow/slack/oauth/start/')
  assert.deepEqual(last().params, { workspace_id: 4 })
})

test('the agent forms ask for the workspace’s Slack, never project 0', async () => {
  await agentsTriggerService.slack({ workspace_id: 4 })
  assert.deepEqual(last(), { method: 'get', url: '/api/agents/slack/', params: { workspace_id: 4 }, body: undefined })
  await agentsTriggerService.connectSlack({ workspace_id: 4 }, 'xoxb-1', 'xapp-1')
  assert.deepEqual(last().params, { workspace_id: 4 })
  await agentsTriggerService.connectSlack({ workspace_id: 4 }, 'xoxb-1', 'xapp-1', undefined, 'A1')
  assert.deepEqual(last().body, { bot: 'xoxb-1', app: 'xapp-1', cloud_app_id: 'A1' })  // one Slack app, one listener
  await agentsTriggerService.slack({ workspace_id: 4 }, { channels: true, fresh: true })
  assert.deepEqual(last().params, { workspace_id: 4, channels: true, fresh: true })  // the poll asks Slack nothing
  const tab = read('pages/DevToolsPage/AgentsLocalTab/index.tsx')
  assert.match(tab, /<TriggerConnections key=\{projectId\} scope=\{slackScope\} \/>/)
  assert.match(tab, /workspaceId != null \? \{ workspace_id: workspaceId \}/)
  const form = read('pages/DevToolsPage/AgentsLocalTab/triggerSlack.tsx')  // the form's and the inspector card's Slack
  assert.match(form, /service\.slack\(project \? \{ project_id: project \} : \{ workspace_id: workspace! \}, \{ channels: true, fresh \}\)/)
  assert.doesNotMatch(read('pages/DevToolsPage/AgentsLocalTab/TriggerConnections.tsx'), /project_id=\$\{projectId\}/)
})

test('the workspace rail’s Integrations is the Integrations page, scoped to the workspace', () => {
  const panels = read('pages/DevToolsPage/capabilityPanels.tsx')
  assert.match(panels, /tab === 'integrations' && <IntegrationsTab projectId=\{null\}/)
  assert.doesNotMatch(panels, /WorkspacePending title="Integrations"/)
  const tab = read('pages/DevToolsPage/IntegrationsTab/index.tsx')
  assert.match(tab, /project !== null \? project : workspaceId != null \? \{ workspaceId \} : null/)
  assert.match(tab, /listRows\(scope, workspaceId,/)
  assert.match(read('pages/DevToolsPage/IntegrationsTab/rows.ts'), /connectionService\.list\(scope\)/)
  // A workspace has no repo of its own: the App connect + repo pick stays a project's.
  assert.match(read('pages/DevToolsPage/IntegrationsTab/IdentitySection.tsx'),
    /s\.def\.key === 'github' && projectId !== undefined/)
  assert.match(read('pages/DevToolsPage/IntegrationsTab/install.ts'),
    /\.\.\.scopeParams\(scope\), integration, name, public_config, secrets/)
})

test('the Integrations page calls its scope by the workspace’s name, and only a connect dialog of Create via AI says this computer', async () => {
  const { load, mount, all } = await import('../test-support/hook_runtime.mjs')
  const { loadTs } = await import('../test-support/ts_bundle.mjs')
  const registry = await loadTs('../src/providers/registry.ts')
  globalThis.window ??= globalThis
  globalThis.location ??= { search: '', href: 'http://localhost/' }
  const { default: Tab } = await load(fileURLToPath(new URL('../src/pages/DevToolsPage/IntegrationsTab/index.tsx', import.meta.url)), {
    '../../../hooks/useActiveWorkspaceId': { useActiveWorkspaceId: () => 4 }, '../../../utils/runnerStatus': { isAppBackendHost: () => true },
    '../../../services/connectionService': { connectionService: { list: async () => [] } },
    '../../../services/integrationsCatalog': { fetchIntegrationsCatalog: async () => ({ engines: [], presets: [], trackers: [] }) },
    '../../../providers/registry': registry, '../../../../providers/registry': registry,
    '../../../services': { devtoolsService: { listWorkspaces: async () => [{ id: 4, name: 'Acme' }] } } })
  const names = async props => {
    const h = mount(Tab, { projectId: null, isLocal: true, ...props })
    await h.settle()
    return new Set([...all(h.tree, 'ConnectionGroups'), ...all(h.tree, 'BrowseDialog'), ...all(h.tree, 'AddDialog')].flatMap(n => n.props.projectName ?? []))
  }
  assert.deepEqual([...await names({})], ['Acme'])
  assert.deepEqual([...await names({ scopeName: 'this computer' })], ['this computer'])
})
