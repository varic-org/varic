// Agents Home and a new agent's setup: your agents as a list, what needs you (failed, can't run,
// waiting on an approval) first and saying why, over the ready-made agents; and "What should it do?"
// with a unique untitled name and starter lines (its model, prefilled, is in the inspector).
//
// Run: node --test apps/frontend/test/agents_home.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, byText, kind, load, mount, text, walk } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'
import { teamModules } from '../test-support/team_modules.mjs'
import { agentModels } from '../test-support/agent_picker.mjs'

globalThis.window ??= globalThis
const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/AgentsLocalTab/', import.meta.url))
const H = await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/homeRows.ts')
const never = () => new Promise(() => {})
const turn = (status, more = {}) => ({ id: 9, status, final_text: '', error: '', started_at: '2026-12-14T09:00:00Z', ended_at: '2026-12-14T09:01:00Z', ...more })
const step = (seq, kind, name = '', payload = {}) => ({ id: seq, turn_id: 9, seq, kind, name, payload, created_at: '' })

test('what needs you: an approval first, then why it can’t run, then a failed last run', () => {
  const failed = { working: 0, last_turn: turn('failed') }
  assert.deepEqual(H.flagOf(failed, null, false), { tone: 'danger', label: 'Failed' })
  assert.deepEqual(H.flagOf(failed, { kind: 'login', provider: 'OpenAI' }, false), { tone: 'warning', label: 'Can’t run', why: 'no OpenAI login' })
  assert.deepEqual(H.flagOf({ working: 1, last_turn: turn('running') }, null, true), { tone: 'warning', label: 'Needs approval' })
  assert.deepEqual(H.flagOf({ working: 1, waiting: 1, last_turn: turn('running') }, null, false), { tone: 'warning', label: 'Needs approval' })
  assert.equal(H.flagOf({ working: 1, last_turn: turn('failed') }, null, false), null, 'working again: not failed')
  assert.equal(H.flagOf({ working: 0, last_turn: turn('done') }, null, false), null)
  assert.equal(H.setupShort({ kind: 'choose' }), 'no model chosen')
  assert.equal(H.setupShort({ kind: 'engine', harness: 'codex' }), 'codex CLI not installed')
  assert.equal(H.setupShort({ kind: 'login', provider: 'your server', server: true }), 'your server isn’t connected')
  assert.equal(H.setupShort({ kind: 'login', provider: 'an AI provider' }), 'no AI provider login')
})

test('the line under a name: why it needs you, else what it does now, else what starts it', () => {
  const steps = [step(1, 'tool_call', 'read', { args: { path: 'a.ts' } }), step(2, 'tool_result', 'read'),
    step(3, 'tool_call', 'edit', { args: { path: 'src/app.ts' } })]
  assert.equal(H.nowLine(steps), 'Now · step 2 · edit src/app.ts')
  assert.equal(H.nowLine([]), 'Now · starting')
  const when = 'Every day at 07:00', busy = { working: 1, last_turn: turn('running') }
  assert.equal(H.rowLine(busy, null, when, steps), 'Now · step 2 · edit src/app.ts')
  assert.equal(H.rowLine(busy, null, when), 'Now · working', 'its steps are not read yet')
  assert.equal(H.rowLine({ working: 0, last_turn: turn('done', { final_text: 'Shipped' }) }, null, when), when)
  const failed = { working: 0, last_turn: turn('failed', { error: 'Rate limited' }) }
  assert.equal(H.rowLine(failed, H.flagOf(failed, null, false), when), 'Rate limited', 'the chip already says Failed')
  const silent = { working: 0, last_turn: turn('failed') }
  assert.equal(H.rowLine(silent, H.flagOf(silent, null, false), when), when, 'no reason given')
  assert.equal(H.rowLine(failed, H.flagOf(failed, { kind: 'choose' }, false), when), 'No model chosen')
  const asking = [step(1, 'approval', '', { id: 'a', text: 'git push' })]
  assert.equal(H.waitsOnYou(asking), true)
  assert.equal(H.waitsOnYou([...asking, step(2, 'approval_result', '', { id: 'a', decision: 'allow' })]), false)
  const flag = H.flagOf(busy, null, true)
  assert.equal(H.rowLine(busy, flag, when, asking), 'git push', 'what it asks for')
  assert.equal(H.rowLine(busy, flag, when), when, 'asked in another chat: its text is not read')
})

test('a row’s state: a chip while it works or needs you, else how its last run ended', () => {
  const of = (agent, flag = null) => H.rowState({ working: 0, last_turn: null, ...agent }, flag)
  assert.deepEqual(of({}), { state: 'idle' })
  assert.deepEqual(of({ last_turn: turn('done') }), { state: 'done' })
  assert.deepEqual(of({ last_turn: turn('cancelled') }), { state: 'stopped' })
  assert.deepEqual(of({ last_turn: turn('queued') }), { state: 'queued', chip: 'Queued' })
  assert.deepEqual(of({ working: 1 }), { state: 'working', chip: 'Working' })
  assert.deepEqual(of({ working: 3 }), { state: 'working', chip: '3 working' })
  assert.deepEqual(of({ working: 1 }, { tone: 'warning', label: 'Needs approval' }), { state: 'attention', chip: 'Needs approval' })
  assert.deepEqual(of({ last_turn: turn('failed') }, { tone: 'danger', label: 'Failed' }), { state: 'failed', chip: 'Failed' })
  assert.equal(H.homeSummary(1, 2), '1 working · 2 need you')
  assert.equal(H.homeSummary(0, 1), '1 needs you')
  assert.equal(H.homeSummary(0, 0), '', 'quiet when all is well')
})

test('the logo beside what starts it is the app its trigger listens in', async () => {
  const { triggerApp } = await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/triggerPresentation.ts')
  assert.equal(triggerApp({ kind: 'mention', config: { channel_id: 'C1' } }), 'slack')
  assert.equal(triggerApp({ kind: 'mention', config: { channel_id: '19:x@thread.tacv2' } }), 'teams')
  assert.equal(triggerApp({ kind: 'mention', config: { channel_id: '*', app: 'teams' } }), 'teams')
  assert.equal(triggerApp({ kind: 'mention', config: { channel_id: '*' } }), undefined, 'any app')
  assert.equal(triggerApp({ kind: 'webhook', config: { github: { event: 'issues', repo: 'a/b' } } }), 'github')
  assert.equal(triggerApp({ kind: 'webhook', config: {} }), undefined)
  assert.equal(triggerApp({ kind: 'schedule', config: { days: [] } }), undefined)
})

test('an untitled agent’s name is unique in the workspace, any case', () => {
  assert.equal(H.untitledName(['General']), 'Untitled agent')
  assert.equal(H.untitledName(['untitled AGENT', 'Untitled agent 2']), 'Untitled agent 3')
})

const R = await loadTs('../src/providers/registry.ts')
const homeModules = async service => ({
  ...teamModules('app'),
  '../agentsCache': await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/agentsCache.ts'),
  '../agentScope': await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/agentScope.ts'),
  '../turnPolling': await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/turnPolling.ts'),
  '../homeRows': H,
  '../triggerPresentation': await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/triggerPresentation.ts'),
  '../AgentSetup': await load(`${DIR}AgentSetup.tsx`, { '../../../services/agentsLocalService': { onBox: () => false }, '../../../providers/registry': R }),
  '../AgentRailRow': await load(`${DIR}AgentRailRow.tsx`, { '../../../components/SlackConnect/useSlack': { pageHandle: () => 'varic' },
    './triggerPresentation': await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/triggerPresentation.ts') }),
  '../TemplateGallery/labels': await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/TemplateGallery/labels.ts'),
  '../../../../services/agentsLocalService': { agentsLocalService: service, onBox: () => false },
  '../../../../components/SlackConnect/useSlack': { pageHandle: () => 'varic' },
  '../../../../utils/apiError': { extractError: (_e, f) => f },
  '../GetAgentsRunning': { GetAgentsRunning: () => null },
})
const local = (id, name, more = {}) => ({ id, name, project_id: 2, workspace_id: 1, box_id: null, provider: 'anthropic', model: 'm', instructions: '',
  tools: [], working: 0, last_turn: null, proactive: '', proactive_tz: '', ...more })

const usage = { totals: { runs: 8, failed: 2 }, daily: [{ date: '2026-12-14', runs: 8, failed: 2 }] }
const template = (key, title, category, missing = []) => ({ key, title, blurb: `${title} blurb.`, category, needs: missing, missing,
  provider_gap: '', inputs: [], triggers: [], try_prompt: '', setup: '' })

test('Home: what needs you first and why, General next, and what starts each', async () => {
  const steps = { 77: { steps: [step(1, 'approval', '', { id: 'x', text: 'git push' })] } }
  const service = { usage: async id => id === 1 ? usage : { totals: { runs: 0, failed: 0 }, daily: [] }, getSteps: async id => steps[id], templates: never, providers: async () => [{ id: 'anthropic', label: 'Anthropic', harness: 'claude' }] }
  const { Home } = await load(`${DIR}Home/index.tsx`, await homeModules(service))
  const used = [], opened = []
  const agents = [local(1, 'Digest', { last_turn: turn('done') }), local(2, 'General'), local(5, 'Notes', { last_turn: turn('failed', { error: 'boom' }), template: 'release-notes' }),
    local(3, 'Fixer', { working: 1, last_turn: turn('running', { id: 77 }) }), local(4, 'Lost', { provider: 'openai' })]
  const triggers = [{ id: 1, agent_id: 1, kind: 'schedule', enabled: true, config: { days: [], time: '07:00' } }]
  const h = mount(Home, { agents, triggers, health: { harnesses: { claude: { installed: true } } }, scope: { workspace_id: 1, box_id: null },
    triggerFailed: false, onOpen: id => opened.push(id), onNew() {}, onTriggers() {}, onUse: k => used.push(k) })
  await h.settle()
  await h.settle()
  const said = text(h.tree)
  assert.match(said, /1 working · 3 need you/)
  assert.doesNotMatch(said, /cloud|on this computer/i, 'where it runs is the workspace’s, never said per group')
  const rows = all(h.tree, 'HomeRow').map(r => r.props.row)
  assert.deepEqual(rows.map(r => r.name), ['Notes', 'Fixer', 'Lost', 'General', 'Digest'])
  const by = Object.fromEntries(rows.map(r => [r.name, r]))
  const seen = ({ face, line, state, chip }) => ({ face, line, state, chip })
  assert.deepEqual(seen(by.Notes), { face: 'chat', line: 'boom', state: 'failed', chip: 'Failed' })
  assert.deepEqual(seen(by.Fixer), { face: 'chat', line: 'git push', state: 'attention', chip: 'Needs approval' })
  assert.deepEqual(seen(by.Lost), { face: 'chat', line: 'No OpenAI login', state: 'attention', chip: 'Can’t run' })
  assert.deepEqual(seen(by.General), { face: 'chat', line: 'Only when you message it', state: 'idle', chip: undefined })
  assert.deepEqual(seen(by.Digest), { face: 'schedule', line: 'Every day at 07:00', state: 'done', chip: undefined })
  assert.deepEqual(by.Digest.week, { days: usage.daily, pct: '75%', tip: 'Last 7 days: 8 runs, 2 failed' })
  assert.equal(by.General.week, null, 'no runs this week: no bars')
  all(h.tree, 'HomeRow').find(r => r.props.row.name === 'Fixer').props.onOpen()
  assert.deepEqual(opened, [3])
  const ready = all(h.tree, 'ReadyMade')[0].props
  assert.deepEqual([...ready.used], ['release-notes'])
  ready.onUse('pr-reviewer')
  assert.deepEqual(used, ['pr-reviewer'])
  h.unmount()
})

test('a row is named by its agent and its status, a calm one too', async () => {
  const { HomeRow } = await load(`${DIR}Home/HomeRow.tsx`, {})
  const named = more => all(mount(HomeRow, { row: { name: 'Digest', face: 'chat', line: '', time: '5m ago', ...more }, tall: true, onOpen() {} }).tree, 'Button')[0].props['aria-label']
  assert.equal(named({ state: 'idle' }), 'Digest · No runs yet')
  assert.equal(named({ state: 'done' }), 'Digest · Done 5m ago')
  assert.equal(named({ state: 'stopped' }), 'Digest · Stopped · 5m ago')
  assert.equal(named({ state: 'failed', chip: 'Failed' }), 'Digest · Failed')
})

test('a row shows its last 7 days as bars and a success rate, then how its last run ended', async () => {
  const { HomeRow } = await load(`${DIR}Home/HomeRow.tsx`, {})
  const row = { name: 'Digest', face: 'chat', line: '', time: '7:00 AM', state: 'done' }
  const shown = more => mount(HomeRow, { row: { ...row, ...more }, tall: true, onOpen() {} }).tree
  const tree = shown({ week: H.week(usage) })
  assert.deepEqual(all(tree, 'DayBars')[0].props.days, usage.daily)
  assert.match(text(tree), /75%/)
  assert.equal(all(shown({ week: null }), 'DayBars').length, 0)
})

test('a row’s icon is the one the Add trigger menu shows, and each start has its own', async () => {
  const kinds = await load(`${DIR}Inspector/triggerKinds.tsx`, {}), { KIND_ICON, KINDS } = kinds
  const { HomeRow } = await load(`${DIR}Home/HomeRow.tsx`, { '../Inspector/triggerKinds': kinds })
  const iconOf = face => all(mount(HomeRow, { row: { name: 'Digest', face, line: '', time: '', state: 'idle' }, tall: true, onOpen() {} }).tree, 'Flex')
    .find(f => f.props.w === '44px').props.children
  const name = icon => kind([icon].flat()[0])
  for (const { kind: k } of KINDS) assert.equal(name(iconOf(k)), kind({ type: KIND_ICON[k] }), k)
  assert.equal(new Set([...KINDS.map(k => k.kind), 'chat'].map(f => name(iconOf(f)))).size, KINDS.length + 1)
})

test('ready-made tiles: the logo of where each works, what is not set up, and Use again once in use', async () => {
  const service = { templates: async () => [template('slack-helper', 'Slack helper', 'slack', ['provider', 'slack']), template('release-notes', 'Release notes', 'schedule'),
    template('new-one', 'New one', 'github')] }
  const { ReadyMade } = await load(`${DIR}Home/ReadyMade.tsx`, await homeModules(service))
  const used = []
  const h = mount(ReadyMade, { scope: { workspace_id: 1, box_id: null }, used: new Set(['release-notes']), onUse: k => used.push(k) })
  await h.settle()
  const tiles = all(h.tree, 'Tile').map(t => mount(t.type, t.props).tree)
  assert.deepEqual(tiles.map(t => all(t, 'VendorMark').map(m => m.props.id)), [['slack'], [], ['github']])
  assert.match(text(tiles[0]), /in a Slack channel\.Use.*Slack not set up/)
  assert.match(text(tiles[1]), /Use again.*In use/)
  assert.match(text(tiles[2]), /New one blurb\./, 'one with no short line says its blurb')
  assert.doesNotMatch(text(tiles[2]), /In use|not set up/)
  byText(tiles[1], 'Button', /^Use again$/).props.onClick()
  assert.deepEqual(used, ['release-notes'])
})

test('Home with nothing yet says so in one line, and ready-made agents still show', async () => {
  const { Home } = await load(`${DIR}Home/index.tsx`, await homeModules({ templates: never }))
  const h = mount(Home, { agents: [], triggers: [], health: null, scope: { workspace_id: 1, box_id: null },
    triggerFailed: false, onOpen() {}, onNew() {}, onTriggers() {}, onUse() {} })
  assert.match(text(h.tree), /No agents yet\./)
  assert.doesNotMatch(text(h.tree), /working|need/)
  assert.equal(all(h.tree, 'ReadyMade').length, 1)
})

test('a blank new agent starts on the first model ready where it runs, shown and changeable (R740)', async () => {
  const picked = []
  const { useAgentModelPicker } = await agentModels({ held: ['openai', 'anthropic'], rows: [{ id: 'gemini-y', name: 'Y', provider: 'google' },
    { id: 'gpt-x', name: 'X', provider: 'openai' }, { id: 'claude-z', name: 'Z', provider: 'anthropic' }] })
  const h = mount(p => useAgentModelPicker(p), { scope: { project_id: 9 }, projectId: 9, workspaceId: null, prefill: id => id === 'anthropic',
    value: { provider: '', model: '', effort: '' }, onChange: p => picked.push(p) })
  await h.settle()
  assert.deepEqual(picked.at(-1), { provider: 'anthropic', model: 'claude-z', effort: '' }, 'connected and its CLI ready; never a vendor by list order')
  const none = []
  const k = mount(p => useAgentModelPicker(p), { scope: { project_id: 9 }, projectId: 9, workspaceId: null,
    value: { provider: '', model: '', effort: '' }, onChange: p => none.push(p) })
  await k.settle()
  assert.deepEqual(none, [], 'without prefill nothing is preselected')
  const only = []
  const o = mount(p => useAgentModelPicker(p), { scope: { project_id: 9 }, projectId: 9, workspaceId: null, prefill: () => true,
    value: { provider: 'openai', model: '', effort: '' }, onChange: p => only.push(p) })
  await o.settle()
  assert.deepEqual(only.at(-1), { provider: 'openai', model: 'gpt-x', effort: '' }, 'the only login here: its first model')
})

test('moved to another project, the prefill waits for that project’s models, never saving the old one’s', async () => {
  const picked = []
  let other
  const { useAgentModelPicker } = await agentModels({ held: ['openai', 'anthropic'],
    rows: p => p === 9 ? [{ id: 'claude-z', name: 'Z', provider: 'anthropic' }] : new Promise(r => { other = r }) })
  const props = { scope: { project_id: 9 }, projectId: 9, workspaceId: null, prefill: () => true,
    value: { provider: 'anthropic', model: 'claude-z', effort: '' }, onChange: p => picked.push(p) }
  const h = mount(p => useAgentModelPicker(p), props)
  await h.settle()
  Object.assign(props, { scope: { project_id: 10 }, projectId: 10, value: { provider: '', model: '', effort: '' } })
  h.render()
  await h.settle()
  assert.deepEqual(picked, [], 'the old project’s list is not this one’s')
  other([{ id: 'gpt-x', name: 'X', provider: 'openai' }])
  await h.settle()
  assert.deepEqual(picked, [{ provider: 'openai', model: 'gpt-x', effort: '' }])
})

test('a new agent’s setup: the question names it, starter lines append, Save and start needs instructions; a taken name is said there', async () => {
  const saved = []
  let cancelled = 0
  const taken = { response: { data: { detail: 'This workspace already has an agent named "Digest". Pick another name.' } } }
  const { AgentForm, blankAgent } = await load(`${DIR}AgentForm.tsx`, {
    '../../../utils/apiError': { extractError: e => e.response?.data?.detail ?? 'failed' },
  })
  const made = blankAgent('Untitled agent 2', 2, 1)
  assert.deepEqual([made.name, made.project_id, made.workspace_id, made.model, made.instructions], ['Untitled agent 2', 2, 1, '', ''])
  assert.equal(blankAgent('x', 0, 4).project_id, null, 'on the workspace page it works on no project')
  const h = mount(AgentForm, { agent: { id: 7, name: 'Untitled agent 2', instructions: '' }, details: true, onDetails() {}, onCancel: () => { cancelled++ },
    onSave: async (patch, start) => { saved.push({ ...patch, start }); throw taken } })
  await h.settle()
  assert.match(text(all(h.tree, 'Text').find(n => n.props.as === 'h1')), /^Set up$/)
  const name = [...walk(h.tree)].find(n => n.props['aria-label'] === 'Name')
  assert.equal(name.props.value, 'Untitled agent 2')
  assert.equal(name.props.placeholder, 'Name it')
  assert.match(text(h.tree), /What should Untitled agent 2 do\?/)
  assert.match(text(h.tree), /When it runs, what it can touch and its model are on the right\./)
  assert.equal(byText(h.tree, 'Button', /^Save and start$/).props.disabled, true, 'nothing to do yet')
  assert.equal(byText(h.tree, 'Button', /^Skip for now$/).props.disabled, false)
  const filling = mount(AgentForm, { agent: { id: 8, name: 'A', instructions: 'Do it' }, details: true, ai: { open: true, applying: true, onToggle() {}, button: {} } }).tree
  for (const end of [/^Save and start$/, /^Skip for now$/, /^Cancel$/]) assert.equal(byText(filling, 'Button', end).props.disabled, true, 'not while Create via AI fills it in')
  name.props.onChange({ target: { value: '' } })
  h.flush()
  assert.match(text(h.tree), /What should this agent do\?/)
  name.props.onChange({ target: { value: 'Digest' } })
  byText(h.tree, 'Button', /Keep it under 10 bullet points\./).props.onClick()
  h.flush()
  byText(h.tree, 'Button', /Link every PR or file you used\./).props.onClick()
  h.flush()
  const box = [...walk(h.tree)].find(n => kind(n) === 'Textarea')
  assert.equal(box.props['aria-label'], 'What should Digest do?', 'the box is named by its question')
  assert.equal(box.props.value, 'Keep it under 10 bullet points.\nLink every PR or file you used.')
  await byText(h.tree, 'Button', /^Save and start$/).props.onClick()
  await h.settle()
  assert.deepEqual(saved[0], { name: 'Digest', instructions: 'Keep it under 10 bullet points.\nLink every PR or file you used.', start: true })
  assert.match(text(all(h.tree, 'Text').find(n => n.props.role === 'alert')), /already has an agent named "Digest"/)
  await byText(h.tree, 'Button', /^Skip for now$/).props.onClick()
  await h.settle()
  assert.equal(saved[1].start, false, 'Skip for now only saves')
  byText(h.tree, 'Button', /^Cancel$/).props.onClick()
  assert.equal(cancelled, 1)
})

test('a new agent’s name saves when the Name box loses focus; unchanged or blank does not, a refusal is said there', async () => {
  const renamed = []
  let refuse = false
  const { AgentForm } = await load(`${DIR}AgentForm.tsx`, {
    '../../../utils/apiError': { extractError: e => e.response?.data?.detail ?? 'failed' },
  })
  const h = mount(AgentForm, { agent: { id: 9, name: 'Untitled agent 3', instructions: '' }, details: true, onDetails() {}, onCancel() {},
    onSave: async () => {}, onRename: async n => { if (refuse) throw { response: { data: { detail: 'Name taken.' } } }; renamed.push(n) } })
  await h.settle()
  const box = () => [...walk(h.tree)].find(n => n.props['aria-label'] === 'Name')
  await box().props.onBlur()
  assert.deepEqual(renamed, [], 'an unchanged name is not sent')
  box().props.onChange({ target: { value: '  ' } })
  h.flush()
  await box().props.onBlur()
  assert.deepEqual(renamed, [], 'a blank name is not sent')
  box().props.onChange({ target: { value: ' Payroll digest ' } })
  h.flush()
  await box().props.onBlur()
  await h.settle()
  assert.deepEqual(renamed, ['Payroll digest'])
  refuse = true
  box().props.onChange({ target: { value: 'Digest' } })
  h.flush()
  await box().props.onBlur()
  await h.settle()
  assert.match(text(all(h.tree, 'Text').find(n => n.props.role === 'alert')), /Name taken\./)
})
