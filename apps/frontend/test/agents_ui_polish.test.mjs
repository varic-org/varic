// Run: node --test apps/frontend/test/agents_ui_polish.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, kind, load, mount, text, walk } from '../test-support/hook_runtime.mjs'
import { teamModules } from '../test-support/team_modules.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'
import { agentModels } from '../test-support/agent_picker.mjs'

globalThis.window ??= globalThis
const SRC = fileURLToPath(new URL('../src/', import.meta.url))
const DIR = `${SRC}pages/DevToolsPage/AgentsLocalTab/`
// The hosted app runs every project's agents on its box; the desktop app on this computer.
const plane = box => ({ '../../../services/agentsLocalService': { onBox: () => box } })
const never = () => new Promise(() => {})

test('while agents and triggers load, the rail does not say there are no triggers', async () => {
  const { AgentList } = await load(`${DIR}AgentList.tsx`)
  const rail = (more) => text(mount(AgentList, { agents: [], selectedId: null, loading: false, connections: false, triggers: false,
    triggerCount: 0, failed: false, onConnections() {}, onTriggers() {}, onSelect() {}, onNew() {}, own: 'computer', ...more }).tree)
  assert.doesNotMatch(rail({ loading: true, triggerTotal: null }), /none yet/)
  assert.match(rail({ triggerTotal: 0 }), /none yet/)
  assert.match(rail({ triggerTotal: 2, triggerCount: 1 }), /1 on/)

  const { default: AgentsLocalTab } = await load(`${DIR}index.tsx`, {
    ...teamModules(),
    '../../../services/agentsLocalService': { agentsLocalService: { listAgents: never, health: never } },
    '../../../services/agentsTriggerService': { agentsTriggerService: { list: never, fires: never } },
  })
  const tab = mount(AgentsLocalTab, { projectId: 2 })
  assert.equal([...walk(tab.tree)].find(n => kind(n) === 'AgentList').props.triggerTotal, null)
  tab.unmount()
})

test('the rules card lets the interval control wrap under its label', async () => {
  const { RulesCard } = await load(`${DIR}RulesCard.tsx`)
  const tree = mount(RulesCard, { rules: [], proactive: 0, disabled: false, onChange() {} }).tree
  const row = [...walk(tree)].find(n => kind(n) === 'Flex' && /Look for work on its own/.test(text(n)) && all(n, 'SegmentedControl').length)
  assert.equal(row.props.wrap, 'wrap')
})

const queued = (id) => ({ id, status: 'queued', prompt: 'hi', started_at: null, ended_at: null })
async function thread(box, turns) {
  const { ChatThread } = await load(`${DIR}ChatThread.tsx`, plane(box))
  const tree = mount(ChatThread, { turns, agentName: 'General', onNew() {}, agent: { id: 1, project_id: 2, tools: [] },
    onRetryWith() {}, onSettled() {}, onCancel() {}, onRetry() {}, onTrigger() {} }).tree
  return { said: all(tree, 'Divider').map(d => d.props.right).join(' ') + text(tree), tree }
}

test('a first turn with nothing running before it does not claim to wait for a current task', async () => {
  const cloud = await thread(true, [queued(1)])
  assert.match(cloud.said, /Waiting for a free slot on the worker/)
  assert.doesNotMatch(cloud.said, /current task/)
  const local = await thread(false, [queued(1)])
  assert.match(local.said, /Starting…/)
  assert.doesNotMatch(local.said, /current task/)
  const behind = await thread(true, [{ ...queued(1), status: 'running' }, queued(2)])
  assert.match(behind.said, /They run in order when the current task finishes/)
  assert.match(behind.said, /Starts after the current task/)
})

test('a command that succeeded with no output says so', async () => {
  const { StepRow } = await load(`${DIR}StepRow.tsx`)
  const at = '2026-10-06T10:00:00Z'
  const step = { id: 1, seq: 1, kind: 'tool_call', name: 'bash', payload: { args: { command: 'rm -rf x' } }, created_at: at }
  const shown = (result) => {
    const h = mount(StepRow, { step, result, working: false })
    all(h.tree, 'Button')[0].props.onClick()
    return text(h.flush())
  }
  assert.match(shown({ id: 2, seq: 2, kind: 'tool_result', name: 'bash', payload: { error: false, text: '' }, created_at: at }), /\(no output\)/)
  assert.match(shown(undefined), /No result recorded\./)
  assert.doesNotMatch(shown({ id: 2, seq: 2, kind: 'tool_result', name: 'bash', payload: { error: true, text: '' }, created_at: at }), /no output/)
})

test('the model field filters by id, and a stored model off the curated rows stays the one shown', async () => {
  const { shownItems } = await load(`${SRC}../../../packages/ui/src/components/searchSelectItems.ts`)
  const contains = (s, q) => s.toLowerCase().includes(q.toLowerCase())
  const items = [{ value: '', label: 'Provider default' }, { value: 'gpt-5.4-nano', label: 'GPT-5.4 nano' }, { value: 'gpt-5.4', label: 'GPT-5.4' }]
  assert.deepEqual(shownItems(items, 'gpt-5.4-nano', contains, true).map(i => i.value), ['gpt-5.4-nano'])
  assert.deepEqual(shownItems(items, 'my-model', contains, true), [{ value: 'my-model', label: 'my-model', endLabel: 'use this' }])
  assert.deepEqual(shownItems(items, 'my-model', contains), [])
  assert.equal(shownItems(items, '', contains, true), items)

  // The form's model is the one model picker, fed by `useAgentModelPicker` over AI Chat's list: a
  // stored model the list lacks is still the one shown, never dropped for the first suggestion.
  const { useAgentModelPicker } = await agentModels({ rows: [{ id: 'gpt-5.4', name: 'GPT-5.4', provider: 'openai' }] })
  const h = mount(p => useAgentModelPicker(p), { scope: { kind: 'project', projectId: 2 }, projectId: 2, workspaceId: null,
    value: { provider: 'openai', model: 'gpt-5.4-nano', effort: '' }, onChange() {} })
  await h.settle()
  const picker = h.tree
  assert.deepEqual(picker.models.map(m => m.id), ['gpt-5.4'])
  assert.deepEqual(picker.value, { model: 'gpt-5.4-nano', provider: 'openai' })
})

test('the header project switcher keeps a reachable tab and drops the rest', async () => {
  const tabs = await load(`${SRC}pages/DevToolsPage/tabs.ts`)
  const went = []
  const Menu = Object.assign(() => null, { Trigger: 'Trigger', Content: 'Content', Item: 'Item', Separator: 'Separator' })
  const { default: NavProjectSwitcher } = await load(`${SRC}design-system/components/NavProjectSwitcher.tsx`, {
    'react-router-dom': { useNavigate: () => to => went.push(to), useSearchParams: () => [new URLSearchParams(search)] },
    '../../services': { devtoolsService: { listProjects: async () => [{ id: 1, name: 'a' }, { id: 2, name: 'b' }] } },
    '../../pages/DevToolsPage/tabs': tabs,
    '@varic/ui': { Menu },
  })
  // Workflows is a project's tab; Agents is the workspace's, so it is a tab a project lacks.
  let search = 'project_id=1&tab=workflows&conv=4'
  const pick = async () => {
    const h = mount(NavProjectSwitcher, { projectId: 1 })
    await h.settle()
    all(h.tree, 'Item').find(n => n.props.value === '2').props.onSelect()
  }
  await pick()
  search = 'project_id=1&tab=nonsense'
  await pick()
  search = 'project_id=1&tab=agents'
  await pick()
  assert.deepEqual(went, ['/devtools?project_id=2&tab=workflows', '/devtools?project_id=2', '/devtools?project_id=2'])
})

test('the app page lists the team’s agents apart from this computer’s; the cloud window links back', async () => {
  const { AgentList } = await load(`${DIR}AgentList.tsx`)
  const base = { agents: [], selectedId: null, loading: false, connections: false, triggers: false, triggerCount: 0,
    triggerTotal: 0, failed: false, onConnections() {}, onTriggers() {}, onSelect() {}, onNew() {} }
  const group = (tree, title) => [...walk(tree)].find(n => kind(n) === 'Group' && n.props.title === title)
  const opened = []
  const app = mount(AgentList, { ...base, own: 'computer',
    team: { kind: 'ready', rows: [{ id: 9, name: 'Triage' }], data: null }, onTeam: id => opened.push(id) }).tree
  assert.ok(group(app, 'Runs on this computer'), 'this computer’s group')
  const cloud = group(app, 'Runs in the cloud')
  assert.ok(cloud, 'a cloud group for the team’s agents')
  const triage = [...walk(cloud)].find(n => kind(n) === 'Button' && /Triage/.test(text(n)))
  triage.props.onClick()
  assert.deepEqual(opened, [9])
  const offline = mount(AgentList, { ...base, own: 'computer',
    team: { kind: 'unavailable', text: 'Team agents appear when you’re back online.', reason: '' } }).tree
  assert.equal(group(offline, 'Runs in the cloud').props.state.kind, 'unavailable')
  const web = mount(AgentList, { ...base, own: 'cloud' }).tree
  assert.equal([...walk(web)].filter(n => kind(n) === 'Group').length, 1, 'the web has only its cloud agents')
  assert.ok(group(web, 'Runs in the cloud'))
  assert.equal(all(web, 'MineLink').length, 0)
  const cloudWindow = mount(AgentList, { ...base, own: 'cloud', mineLink: '/devtools?tab=agents' }).tree
  assert.equal(all(group(cloudWindow, 'Runs on this computer'), 'MineLink')[0].props.path, '/devtools?tab=agents')
})
