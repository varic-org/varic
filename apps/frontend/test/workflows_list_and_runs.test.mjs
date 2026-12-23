// The Workflows list deletes a workflow after asking once; a run opens by its link even when its
// workflow is gone; and ▶ Run in the builder opens the run while it is still working.
// Run: node --test apps/frontend/test/workflows_list_and_runs.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, kind, load, mount, text, walk } from '../test-support/hook_runtime.mjs'

const SRC = fileURLToPath(new URL('../src/', import.meta.url))
const TAB = `${SRC}pages/DevToolsPage/WorkflowsTab/`
const SERVICE = '../../../services/workflowService'
const named = name => Object.defineProperty(() => null, 'name', { value: name })
const ui = new Proxy({}, { get: (made, k) => k === '__esModule' ? true
  : made[k] ??= k === 'useColorMode' ? () => ({ colorMode: 'light' }) : named(k) })
const apiError = await load(`${SRC}utils/apiError.ts`)
const def = (over = {}) => ({ id: 3, name: 'Nightly', version: 1, is_active: false, nodes: [], edges: [], ...over })

const list = async service => {
  const { WorkflowList, WorkflowListRow } = await load(`${TAB}WorkflowListView.tsx`, {
    [SERVICE]: { workflowService: service }, '../../../utils/apiError': apiError, '@varic/ui': ui,
  })
  return { WorkflowList, WorkflowListRow }
}
const listProps = over => ({ defs: [def()], projectId: 7, connRepo: '', onCreate() {}, onOpen() {}, onSetActive() {}, onDefsRefresh() {}, ...over })
const ask = tree => all(tree, 'ConfirmDialog')[0]

test('a row offers Delete by the workflow’s name, and not while it is running', async () => {
  const { WorkflowListRow } = await list({})
  const row = over => mount(WorkflowListRow, { def: def(over), projectId: 7, first: true, connRepo: '', onOpen() {}, onSetActive() {}, onDelete() {}, onDefsRefresh() {} }).tree
  const button = tree => [...walk(tree)].find(n => n.props['aria-label'] === 'Delete Nightly')
  assert.equal(button(row()).props.disabled, false)
  assert.equal(button(row({ last_run: { id: 1, status: 'running' } })).props.disabled, true)
})

test('Delete asks once, deletes for this project, and the list is read again', async () => {
  const calls = []; let refreshed = 0
  const { WorkflowList } = await list({ deleteDefinition: async (id, pid) => { calls.push([id, pid]) } })
  const h = mount(WorkflowList, listProps({ onDefsRefresh: () => { refreshed += 1 } }))
  assert.equal(ask(h.tree), undefined, 'nothing is asked until Delete is pressed')
  all(h.tree, 'WorkflowListRow')[0].props.onDelete(def())
  const dialog = ask(h.flush())
  assert.deepEqual([dialog.props.title, dialog.props.action], ['Delete "Nightly"?', 'Delete'])
  assert.equal(dialog.props.consequence, 'It stops running, and its past runs can no longer be opened from here. This can’t be undone.')
  dialog.props.onConfirm()
  await h.settle()
  assert.deepEqual(calls, [[3, 7]])
  assert.equal(refreshed, 1)
  assert.equal(ask(h.tree), undefined, 'the dialog closes')
})

test('Cancel deletes nothing; a refusal stays in the dialog in the server’s words', async () => {
  let asked = 0
  const refuse = async () => { asked += 1; throw { response: { data: { detail: 'Workflow not found' } } } }
  const { WorkflowList } = await list({ deleteDefinition: refuse })
  const h = mount(WorkflowList, listProps())
  all(h.tree, 'WorkflowListRow')[0].props.onDelete(def())
  ask(h.flush()).props.onCancel()
  assert.equal(ask(h.flush()), undefined)
  assert.equal(asked, 0)
  all(h.tree, 'WorkflowListRow')[0].props.onDelete(def())
  ask(h.flush()).props.onConfirm()
  await h.settle()
  assert.equal(ask(h.tree).props.error, 'Workflow not found')
  assert.equal(ask(h.tree).props.busy, false)
})

test('with no workflows left the list shows its empty state', async () => {
  const { WorkflowList } = await list({})
  const tree = mount(WorkflowList, listProps({ defs: [] })).tree
  assert.equal(all(tree, 'EmptyState')[0].props.title, 'No workflows yet')
  assert.equal(all(tree, 'WorkflowListRow').length, 0)
})

const tab = async service => (await load(`${TAB}index.tsx`, {
  [SERVICE]: { workflowService: service },
  './WorkflowListView': { WorkflowList: named('WorkflowList') },
  './WorkflowBuilder': { WorkflowBuilder: named('WorkflowBuilder') },
  './DetachedRun': { DetachedRun: named('DetachedRun') },
  './useProjectRepo': { useProjectRepo: () => '' },
})).default
const linked = async service => {
  const asked = []
  const h = mount(await tab({ getRun: async (id, pid) => { asked.push([id, pid]); return service.getRun() }, listDefinitions: service.listDefinitions }),
    { projectId: 7, initialRunId: 5 })
  return { tree: await h.settle(), asked }
}

test('a run whose workflow is gone opens above the list, in a project with no workflows', async () => {
  const run = { id: 5, status: 'failed', definition_id: null, error: 'it broke', node_runs: [] }
  const { tree, asked } = await linked({ listDefinitions: async () => [], getRun: () => run })
  assert.deepEqual(asked, [[5, 7]], 'asked once, for this project')
  assert.equal(all(tree, 'DetachedRun')[0].props.run, run)
  assert.equal(all(tree, 'WorkflowList').length, 1, 'the list stays on screen')
})

test('a run that cannot be fetched says so, on an empty list too', async () => {
  const { tree } = await linked({ listDefinitions: async () => [], getRun: () => { throw new Error('404') } })
  assert.match(text(tree), /Run #5 could not be opened — it may have been deleted\./)
  assert.equal(all(tree, 'DetachedRun').length, 0)
})

test('a run whose workflow exists still opens in that workflow’s builder', async () => {
  const { tree } = await linked({ listDefinitions: async () => [def()], getRun: () => ({ id: 5, definition_id: 3, node_runs: [] }) })
  assert.equal(kind(tree), 'WorkflowBuilder')
  assert.deepEqual([tree.props.def.id, tree.props.initialView, tree.props.initialRunId], [3, 'runs', 5])
})

test('▶ Run in the builder opens the run as soon as it exists, before the request ends', async t => {
  t.mock.timers.enable({ apis: ['setInterval'] })
  const lists = [[{ id: 8 }], [{ id: 8 }], [{ id: 9 }]]
  let finish
  const service = {
    updateDefinition: async () => ({}),
    listRuns: async () => lists.shift() ?? [{ id: 9 }],
    runDefinition: () => new Promise(resolve => { finish = resolve }),
  }
  const { builderActions } = await load(`${TAB}builderActions.ts`, { [SERVICE]: { workflowService: service } })
  const seen = { opened: [], views: [], active: [] }
  const noop = () => {}
  const { runNow } = builderActions({
    projectId: 7, name: 'Nightly', nodes: [], edges: [], activeRun: null, defIdRef: { current: 3 }, activeRef: { current: false },
    setActiveRun: r => seen.active.push(r), setBuilderView: v => seen.views.push(v), openRun: id => seen.opened.push(id),
    setRunning: noop, setStopping: noop, setSaving: noop, setNotice: noop, setSelId: noop, setSelEdgeId: noop,
    refreshActiveRun: noop, closeRunPop: noop, onExit: noop, onDefsRefresh: noop,
  })
  const turn = async () => { for (let i = 0; i < 5; i++) await new Promise(r => setImmediate(r)) }
  const running = runNow()
  await turn()
  t.mock.timers.tick(1000); await turn()
  assert.deepEqual(seen.opened, [], 'run #8 was there before: not this run')
  t.mock.timers.tick(1000); await turn()
  assert.deepEqual([seen.opened, seen.views, seen.active], [[9], ['runs'], []])
  t.mock.timers.tick(5000); await turn()
  assert.deepEqual(seen.opened, [9], 'followed once')
  finish({ id: 9, status: 'done', node_runs: [] })
  await running
  assert.deepEqual(seen.active.map(r => r.status), ['done'])
})
