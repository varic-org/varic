// The Projects page's Create, RUN: what it hands `storeCreateExtras` from the shell's answer on
// the desktop and from the create's own answer on the web (R616). Nothing joins the page's join
// lines but this: `createExtras` is tested as a sink in create_ai_scope.test.mjs.
//
// Run: node --test apps/frontend/test/projects_page_create.test.mjs
import { beforeEach, test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { load, mount, walk } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

const calls = []
const devtoolsService = {
  listProjects: async () => [],
  listWorkspaces: async () => [{ id: 9, status: 'active', harness_id: null }, { id: 4, status: 'active', harness_id: null }],
  saveWorkspaceKeys: async (ws, keys) => { calls.push(['saveWorkspaceKeys', ws, keys]) },
  setDefaultHarness: async (ws, h) => { calls.push(['setDefaultHarness', ws, h]) },
  putCredentials: async (id, body) => { calls.push(['putCredentials', id, body]) },
  createProject: async () => ({ id: 7, workspace_id: 4 }),
}
let shellAnswer
globalThis.window = {
  varic: { addProject: async () => shellAnswer },
  location: { search: '', href: 'http://x/' },
  history: { replaceState() {} },
}
globalThis.document = { documentElement: { classList: { toggle() {}, remove() {} } } }

const [cloudProjects, routeCaveat, apiError] = await Promise.all([
  loadTs('../src/utils/cloudProjects.ts'), loadTs('../src/utils/routeCaveat.ts'), loadTs('../src/utils/apiError.ts'),
])
const service = { devtoolsService }
const { default: ProjectsPage } = await load(fileURLToPath(new URL('../src/pages/ProjectsPage.tsx', import.meta.url)), {
  'react-router-dom': { useNavigate: () => () => {}, useLocation: () => ({ search: '' }) },
  '../services/devtoolsService': service,
  '../../services/devtoolsService': service,
  '../utils/runnerStatus': { isLocalDesktopRunner: m => m === 'local', isAppBackendHost: () => false, isCloudWindowHost: () => false, isLocalProject: () => false },
  '../utils/cloudProjects': cloudProjects,
  '../utils/routeCaveat': routeCaveat,
  '../../utils/routeCaveat': routeCaveat,
  '../utils/apiError': apiError,
  '../../utils/apiError': apiError,
})

async function create(...args) {
  const h = mount(ProjectsPage, {})
  await h.settle()
  const modal = [...walk(h.tree)].find(n => typeof n.props.onSubmit === 'function' && 'initialValues' in n.props)
  const res = await modal.props.onSubmit(...args)
  await h.settle()
  h.unmount()
  return res
}
// name, repo, githubToken, anthropicKey, rulebook, executionMode, harnessId, oauthToken, folder,
// appEnv, providerKeys, githubConnectId, setup, modelAccess, myModel, aiScope, workspaceId
const desktopClaude = () => create('demo', '', undefined, undefined, false, 'local', 'claude', 'sk-ant-oat-tok', '/x',
  undefined, undefined, undefined, false, 'subscription', undefined, 'workspace', 9)

beforeEach(() => { calls.length = 0 })

test('desktop: a Claude sign-in the shell could not keep for the workspace chooses no workspace AI', async () => {
  shellAnswer = { ok: true, project: { id: 7 }, warning: 'not kept', warning_kind: 'credential' }
  assert.deepEqual(await desktopClaude(), { ok: true })
  assert.deepEqual(calls.filter(c => c[0] === 'setDefaultHarness'), [])
})

test('desktop: a sign-in the workspace holds makes Claude the workspace AI, there', async () => {
  shellAnswer = { ok: true, project: { id: 7 } }
  await desktopClaude()
  assert.deepEqual(calls.filter(c => c[0] === 'setDefaultHarness'), [['setDefaultHarness', 9, 'claude']])
})

test('web: the keys go to the workspace the project was created in, not the one the wizard named', async () => {
  await create('demo', 'acme/demo', undefined, undefined, false, 'cloud', 'codex', undefined, undefined,
    undefined, { openai: 'sk-o' }, undefined, false, '', undefined, 'workspace', 9)
  assert.deepEqual(calls.filter(c => c[0] !== 'putCredentials'), [
    ['saveWorkspaceKeys', 4, { openai: 'sk-o' }], ['setDefaultHarness', 4, 'codex'],
  ])
})
