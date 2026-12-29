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
  // The workspace's one loading skeleton, never bare text: the tab-switch e2e reads an empty
  // content area as a blank window unless the page or its skeleton is drawn.
  assert.equal([...walk(tab.tree)].some(n => kind(n) === 'PageSkeleton'), true)
  assert.equal([...walk(tab.tree)].some(n => kind(n) === 'Home'), false, 'Home never says "nothing yet" before the list is read')
  tab.unmount()
})

test('the page reads the triggers of the workspace it shows, and drops another workspace\'s late answer', async () => {
  let workspace = { id: 1 }
  const reads = [], fires = [], late = []
  const { default: AgentsLocalTab } = await load(`${DIR}index.tsx`, {
    ...teamModules(),
    '../../../hooks/useActiveWorkspaceId': { useActiveWorkspace: () => workspace },
    '../../../services/agentsLocalService': { agentsLocalService: { listAgents: async () => [], health: never } },
    '../../../services/agentsTriggerService': { agentsTriggerService: {
      list: id => { reads.push(id); return new Promise(done => late.push(done)) },
      fires: async id => { fires.push(id); return [] },
    } },
  })
  const h = mount(AgentsLocalTab, { projectId: 0 })
  try {
    await h.settle()
    workspace = { id: 2 }
    h.render()
    await h.settle()
    assert.deepEqual([reads, fires], [[1, 2], [1, 2]])
    const trigger = id => ({ id, agent_id: id, kind: 'webhook', enabled: true, config: {} })
    late[1]([trigger(20)]); await h.settle()
    late[0]([trigger(10)]); await h.settle()
    assert.deepEqual(all(h.tree, 'Home')[0].props.triggers.map(t => t.id), [20])
  } finally { h.unmount() }
})

test('a chat a person started from outside the app names them on its chip', async () => {
  const { sourceLabel } = await load(`${DIR}threadParts.tsx`)
  assert.equal(sourceLabel('trigger', 'Chrome extension build #3', 'You'), 'You · Chrome extension build #3')
  assert.equal(sourceLabel('trigger', 'Chrome extension build #3'), 'Trigger · Chrome extension build #3')
  assert.equal(sourceLabel('trigger', 'Slack #support · @alice', 'Asha'), 'Slack · #support')
  assert.equal(sourceLabel('ui', '', 'Asha'), 'You')
})

test('a chat nobody typed says what started it', async () => {
  const { startedBy } = await load(`${DIR}threadParts.tsx`)
  const daily = { id: 6, kind: 'schedule', enabled: true, config: { days: [], time: '09:00' } }
  assert.equal(startedBy({ origin: 'proactive', trigger_id: null }, []), 'your scheduled check')
  assert.match(startedBy({ origin: '', trigger_id: 6 }, [daily]), /^your trigger ".*09:00.*"$/)
  assert.equal(startedBy({ origin: '', trigger_id: 7 }, [daily]), 'a trigger')
})

test('the Scheduled check fits the 320px details pane: a fixed-width select that wraps under its label', async () => {
  const { ScheduledCheck } = await load(`${DIR}RulesCard.tsx`)
  const tree = mount(ScheduledCheck, { proactive: '', tz: '', disabled: false, onChange() {} }).tree
  const row = [...walk(tree)].find(n => kind(n) === 'Flex' && /Scheduled check/.test(text(n)) && all(n, 'OptionSelect').length)
  assert.equal(row.props.wrap, 'wrap')
  const how = all(row, 'OptionSelect')[0]
  assert.equal(how.props['aria-label'], 'How often')
  assert.deepEqual(how.props.items.map(i => i.label), ['Off', 'Hourly', 'Every 4h', 'Daily', 'Custom'])
  assert.equal(all(tree, 'SegmentedControl').length, 0, 'five segments clipped "Custom" in the pane')
})

const queued = (id) => ({ id, status: 'queued', prompt: 'hi', started_at: null, ended_at: null })
async function thread(box, turns, more = {}) {
  const { ChatThread } = await load(`${DIR}ChatThread.tsx`, plane(box))
  const tree = mount(ChatThread, { turns, agentName: 'General', onNew() {}, agent: { id: 1, project_id: 2, tools: [] },
    onRetryWith() {}, onSettled() {}, onCancel() {}, onRetry() {}, onTrigger() {}, ...more }).tree
  return { said: all(tree, 'Divider').map(d => d.props.right).join(' ') + text(tree), tree }
}
const message = (id, text) => ({ id, text, source: 'app', created_at: null })

test('messages that wait show under Up next, each can be taken back, and they are answered together', async () => {
  const taken = []
  const { said, tree } = await thread(true, [{ ...queued(1), status: 'running' }],
    { waiting: [message(7, 'second'), message(8, 'third')], onTakeBack: id => taken.push(id) })
  assert.match(said, /They run when the current task finishes/)
  assert.deepEqual(all(tree, 'Bubble').map(b => b.props.text), ['second', 'third'])
  assert.match(said, /Answered together when the current task finishes/)
  all(tree, 'Button').filter(b => /Take back/.test(text(b)))[1].props.onClick()
  assert.deepEqual(taken, [8])
})

test('a run that answered several messages shows one bubble for each', async () => {
  const { UserMessage } = await load(`${DIR}threadParts.tsx`)
  const turn = { id: 1, source: 'ui', origin: '', prompt: 'second\n\nthird', started_at: null,
    messages: [message(7, 'second'), message(8, 'third')] }
  assert.deepEqual(all(mount(UserMessage, { turn }).tree, 'Bubble').map(b => b.props.text), ['second', 'third'])
  assert.deepEqual(all(mount(UserMessage, { turn: { ...turn, messages: undefined } }).tree, 'Bubble').map(b => b.props.text),
    ['second\n\nthird'])
})

test('a first turn with nothing running before it does not claim to wait for a current task', async () => {
  const cloud = await thread(true, [queued(1)])
  assert.match(cloud.said, /Waiting for a free slot on the worker/)
  assert.doesNotMatch(cloud.said, /current task/)
  const local = await thread(false, [queued(1)])
  assert.match(local.said, /Starting…/)
  assert.doesNotMatch(local.said, /current task/)
  const behind = await thread(true, [{ ...queued(1), status: 'running' }, queued(2)])
  assert.match(behind.said, /They run when the current task finishes/)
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

test("the web tools' steps say web, never the file Search", async () => {
  const { StepRow } = await load(`${DIR}StepRow.tsx`)
  const at = '2026-12-14T10:00:00Z'
  const said = (name, args) => text(mount(StepRow, { step: { id: 1, seq: 1, kind: 'tool_call', name, payload: { args }, created_at: at }, working: false }).flush())
  assert.match(said('mcp__varic__slack_post', { channel: 'alerts', text: 'Late.' }), /^post ?#alerts on Slack · Late\./)
  assert.match(said('teams_post', { channel: 'Ops › Alerts', text: 'Late.' }), /^post ?Ops › Alerts on Teams · Late\./)
  assert.match(said('web_search', { queries: ['varic'] }), /web search/)
  assert.match(said('web_fetch', { url: 'https://example.com/' }), /read page/)
  assert.doesNotMatch(said('web_fetch', { url: 'https://example.com/' }), /web_fetch/)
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

test('a turn’s thinking is one folded step, opened on a click', async () => {
  const { StepRow } = await load(`${DIR}StepRow.tsx`)
  const step = { id: 1, seq: 1, kind: 'thinking', name: 'assistant', payload: { text: 'Compare 9.11 and 9.9.' }, created_at: '2026-11-15T10:00:00Z' }
  const h = mount(StepRow, { step, working: false })
  const folded = h.flush()
  assert.match(text(folded), /Thinking/)
  assert.doesNotMatch(text(folded), /Compare/)
  all(folded, 'Button')[0].props.onClick()
  assert.match(text(h.flush()), /Compare 9\.11 and 9\.9\./)
})

test('a ring by the model shows how full its context was at the chat’s last answer', async () => {
  const { ContextRing, lastContext } = await load(`${DIR}ContextRing.tsx`)
  const meter = props => [...walk(mount(ContextRing, props).tree)].find(n => n.props?.role === 'meter')
  const ring = meter({ used: 5420, window: 32768 })
  assert.equal(ring.props['aria-valuenow'], 17)
  assert.match(ring.props.title, /5\.4k of 32\.8k tokens/)
  assert.equal(meter({ used: 5420, window: 0 }), undefined, 'no window measured: no ring')
  assert.equal(meter({ used: 0, window: 32768 }), undefined)
  const drawn = [...walk(ring)].find(n => kind(n) === 'ProgressRing').props
  assert.deepEqual([drawn.track, drawn.trackOpacity, drawn.radius], ['currentColor', 0.2, 6], 'its own faint track, not the chat ring’s')
  const turn = (id, usage) => ({ id, usage })
  assert.deepEqual(lastContext([turn(1, { context: 900 }), turn(2, { input: 5 }), turn(3, { context: 1200, window: 200000 }), turn(4, undefined)]),
    { used: 1200, window: 200000, parts: undefined }, 'the CLI’s own window, when it named one')
  assert.deepEqual(lastContext([]), { used: 0, window: 0, parts: undefined })
})

test('clicking the ring says what fills the context, like a breakdown by part', async () => {
  const { ContextRing } = await load(`${DIR}ContextRing.tsx`)
  const parts = { instructions: 500, memory: 300, message: 20, turn: 1800, rest: 2800, resumed: false }
  const shown = text(mount(ContextRing, { used: 5420, window: 32768, parts }).tree)
  assert.match(shown, /17% used/)
  assert.match(shown, /5\.4k \/ 32\.8k/)
  for (const row of [/Agent’s job and Varic rules\s*500\s*1\.5%/, /Memory notes\s*300/, /Your message\s*20/,
    /This turn’s work\s*1\.8k/, /The CLI’s own prompt and tools\s*2\.8k/, /Free\s*27\.3k/]) assert.match(shown, row)
  assert.match(text(mount(ContextRing, { used: 5420, window: 32768, parts: { ...parts, resumed: true } }).tree),
    /The CLI’s own prompt and tools, and the chat so far/)
  assert.doesNotMatch(text(mount(ContextRing, { used: 5420, window: 32768 }).tree), /Memory notes/, 'an older turn has no parts')
})
