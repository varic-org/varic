// Run: node --test apps/frontend/test/agents_checklist_reopen.test.mjs
import { afterEach, test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, load, mount } from '../test-support/hook_runtime.mjs'

const ENTRY = fileURLToPath(new URL('../src/pages/DevToolsPage/Onboarding/index.tsx', import.meta.url))
const CLOUD = 1_000_001
const LOCAL = 2
const store = new Map()
globalThis.localStorage = { getItem: k => store.get(k) ?? null, setItem: (k, v) => store.set(k, v), removeItem: k => store.delete(k) }
globalThis.document = { hidden: false, activeElement: null, addEventListener() {}, removeEventListener() {}, getElementById: () => null }

const step = (key, state) => ({ key, state, title: key, detail: '', reason: '', action: null })
// poll_s 0: the readiness poll re-renders the hook, so a changed prop takes effect on the next poll.
const readiness = id => id === CLOUD
  ? { complete: false, done_count: 1, total: 4, poll_s: 0, workspace_id: 9,
    box: { id: 1, name: 'b', os: 'linux', online: true, connecting: false, last_seen_at: 'now' },
    steps: [step('box', 'done'), step('rulebook', 'todo'), step('setup', 'todo')] }
  : { complete: false, done_count: 0, total: 4, poll_s: 0, workspace_id: null, box: null, steps: [step('repo', 'todo')] }
const { useOnboarding } = await load(ENTRY, {
  'react-router-dom': { useSearchParams: () => [new URLSearchParams(), () => {}] },
  '../../../services': { devtoolsService: { listWorkspaces: async () => [], getBoxMove: async () => ({ state: 'idle', boxes: [] }) } },
  '../../../services/devtoolsService/boxesApi': { boxesApi: { getReadiness: async id => ({ body: readiness(id), etag: '' }), listBoxes: async () => [] } },
})

const mounted = []
afterEach(() => mounted.splice(0).forEach(h => h.unmount()))  // stops the polls, pass or fail
async function page(given) {
  const props = { projectName: 'p', onGo() {}, ...given }
  const h = mount(useOnboarding, props)
  mounted.push(h)
  await h.settle()
  return { h, props, open: () => all(h.tree.panel, 'ChecklistPanel')[0].props.open }
}

for (const [how, hide] of [['leaving the project', p => { p.projectId = LOCAL }], ['opening Your box', p => { p.tab = 'runner' }]]) {
  test(`a checklist hidden by ${how} does not reopen on reload`, async () => {
    store.clear()
    const first = await page({ projectId: CLOUD, tab: 'agents' })
    assert.equal(first.open(), true)
    hide(first.props)
    await new Promise(r => setTimeout(r, 10))  // the next poll
    await first.h.settle()
    first.h.unmount()
    assert.equal((await page({ projectId: CLOUD, tab: 'agents' })).open(), false)
  })
}

test('a checklist left open still comes back on reload', async () => {
  store.clear()
  const first = await page({ projectId: CLOUD, tab: 'agents' })
  first.h.unmount()
  assert.equal((await page({ projectId: CLOUD, tab: 'agents' })).open(), true)
})
