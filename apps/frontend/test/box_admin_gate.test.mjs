// Adding a box and minting its install command are an admin's (R538): the rule lives in the hook
// that mints, so no door — the checklist's inline command included — calls addBox or
// installCommand for a plain member, who would only get a 403.
//
// Run: node --test apps/frontend/test/box_admin_gate.test.mjs
import { afterEach, test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { all, kind, load, mount } from '../test-support/hook_runtime.mjs'

const src = rel => fileURLToPath(new URL(`../src/pages/DevToolsPage/${rel}`, import.meta.url))
const store = new Map()
globalThis.localStorage = { getItem: k => store.get(k) ?? null, setItem: (k, v) => store.set(k, v), removeItem: k => store.delete(k) }
globalThis.document = { hidden: false, activeElement: null, addEventListener() {}, removeEventListener() {}, getElementById: () => null }

const minted = []
const install = { install_command: 'curl x | sh', box: { id: 4, last_seen_at: null } }
const boxesApi = {
  addBox: async ws => { minted.push(['addBox', ws]); return install },
  installCommand: async (ws, id) => { minted.push(['installCommand', ws, id]); return install },
  listBoxes: async () => [],
}
let role = 'member'
const step = (key, state) => ({ key, state, title: key, detail: '', reason: '', action: null })
const readiness = { complete: false, done_count: 0, total: 4, poll_s: 0, workspace_id: 9, box: null,
  steps: [step('box', 'todo'), step('rulebook', 'todo'), step('setup', 'todo')] }
const modules = {
  'react-router-dom': { useSearchParams: () => [new URLSearchParams(), () => {}] },
  '../../../services': { devtoolsService: {
    listWorkspaces: async () => [{ id: 9, status: 'active', role }],
    getBoxMove: async () => ({ state: 'idle', boxes: [] }),
  } },
  '../../../services/devtoolsService/boxesApi': { boxesApi: { ...boxesApi, getReadiness: async () => ({ body: readiness, etag: '' }) } },
}
const { useAddServer } = await load(src('Onboarding/useAddServer.ts'), modules)
const { useOnboarding } = await load(src('Onboarding/index.tsx'), modules)
const S = await load(src('Onboarding/onboardingState.ts'))

const mounted = []
afterEach(() => { mounted.splice(0).forEach(h => h.unmount()); minted.length = 0; store.clear() })
const run = (hook, props) => { const h = mount(hook, props); mounted.push(h); return h }
const hookProps = admin => ({ workspaceId: 9, admin, projectId: 7, reuseBoxId: null, inline: false, onConnected() {} })

test('the hook never mints for a member: no addBox, no installCommand, nothing pending', async () => {
  const h = run(useAddServer, { ...hookProps(false), inline: true, reuseBoxId: 3 })
  await h.settle()
  h.tree.open()
  h.tree.openFor(3)
  await h.settle()
  assert.deepEqual(minted, [])
  assert.equal(h.tree.pending, null)
})

test('for an admin the same hook mints: inline reuses the unseen box, Add mints a new one', async () => {
  const h = run(useAddServer, { ...hookProps(true), inline: true, reuseBoxId: 3 })
  await h.settle()
  assert.deepEqual(minted, [['installCommand', 9, 3]])
  assert.equal(h.tree.pending.install, install)
  const b = run(useAddServer, hookProps(true))
  b.tree.open()
  await b.settle()
  assert.deepEqual(minted.at(-1), ['addBox', 9])
})

async function checklist(as) {
  role = as
  const h = run(useOnboarding, { projectId: 7, projectName: 'p', tab: 'agents', onGo() {} })
  await h.settle()
  const panel = all(h.tree.panel, 'ChecklistPanel')[0]
  assert.equal(panel.props.open, true)
  return panel.props.connect
}

test('a member opening the checklist with no box is told to ask an admin, and nothing is minted', async () => {
  const connect = await checklist('member')
  assert.equal(kind(connect), 'AskAnAdmin')
  assert.deepEqual(minted, [])
})

test('an admin opening the same checklist gets the inline install command', async () => {
  const connect = await checklist('admin')
  assert.equal(kind(connect), 'ConnectInline')
  assert.deepEqual(minted, [['addBox', 9]])
})

test('box admin is an allow-list, like the backend: a role it does not know is not an admin', () => {
  const ws = r => [{ id: 1, status: 'active', role: r }]
  assert.equal(S.canAdminBoxes(ws('owner'), 1), true)
  assert.equal(S.canAdminBoxes(ws('admin'), 1), true)
  assert.equal(S.canAdminBoxes(ws('member'), 1), false)
  assert.equal(S.canAdminBoxes(ws('viewer'), 1), false)
})

test('Settings › Box gates Reinstall and Remove on box admin, and hands its hooks that answer', () => {
  const page = readFileSync(src('SettingsTab/BoxSection.tsx'), 'utf8')
  assert.match(page, /setAdmin\(canAdminBoxes\(ws, workspaceId\)\)/)
  assert.doesNotMatch(page, /canManageBoxes/)
  assert.match(page, /reinstallOffer\(current, admin\)/)
  assert.match(page, /\{admin && cleanup\.removable && \(/)
  assert.equal([...page.matchAll(/useAddServer\(\{\s*workspaceId, admin,/g)].length, 2)
})
