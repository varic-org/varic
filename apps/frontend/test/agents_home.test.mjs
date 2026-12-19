// Agents Home and a new agent's setup: each agent as a sentence row with its last outcome, what
// needs you (failed, can't run, waiting on an approval), its last 7 days; and "What should it do?"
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
  assert.deepEqual(H.flagOf(failed, { kind: 'login', provider: 'OpenAI' }, false), { tone: 'warning', label: 'Can’t run: no OpenAI login' })
  assert.deepEqual(H.flagOf({ working: 1, last_turn: turn('running') }, null, true), { tone: 'warning', label: 'Needs approval' })
  assert.deepEqual(H.flagOf({ working: 1, waiting: 1, last_turn: turn('running') }, null, false), { tone: 'warning', label: 'Needs approval' })
  assert.equal(H.outcomeLine({ working: 1, waiting: 1, last_turn: turn('running') }, 'Now · step 2'), 'Now · needs approval')
  assert.equal(H.flagOf({ working: 1, last_turn: turn('failed') }, null, false), null, 'working again: not failed')
  assert.equal(H.flagOf({ working: 0, last_turn: turn('done') }, null, false), null)
  assert.equal(H.setupShort({ kind: 'choose' }), 'no model chosen')
  assert.equal(H.setupShort({ kind: 'engine', harness: 'codex' }), 'codex CLI not installed')
  assert.equal(H.setupShort({ kind: 'login', provider: 'your server', server: true }), 'your server isn’t connected')
  assert.equal(H.setupShort({ kind: 'login', provider: 'an AI provider' }), 'no AI provider login')
})

test('the outcome line: Now · step N · what it does, else how the last run ended, else no runs', () => {
  const steps = [step(1, 'tool_call', 'read', { args: { path: 'a.ts' } }), step(2, 'tool_result', 'read'),
    step(3, 'tool_call', 'edit', { args: { path: 'src/app.ts' } })]
  assert.equal(H.nowLine(steps), 'Now · step 2 · edit src/app.ts')
  assert.equal(H.nowLine([]), 'Now · starting')
  assert.equal(H.outcomeLine({ working: 1, last_turn: turn('running') }, 'Now · step 2 · edit x'), 'Now · step 2 · edit x')
  assert.equal(H.outcomeLine({ working: 0, last_turn: turn('done', { final_text: '## Shipped 3 fixes\nmore' }) }), 'Last: Shipped 3 fixes')
  assert.equal(H.outcomeLine({ working: 0, last_turn: turn('failed', { error: 'Rate limited' }) }), 'Last: Failed: Rate limited')
  assert.equal(H.outcomeLine({ working: 0, last_turn: null }), 'No runs yet')
  const asking = [step(1, 'approval', '', { id: 'a', text: 'git push' })]
  assert.equal(H.waitsOnYou(asking), true)
  assert.equal(H.waitsOnYou([...asking, step(2, 'approval_result', '', { id: 'a', decision: 'allow' })]), false)
})

test('the week: success rate over its runs, a dash with none; the summary counts who needs you', () => {
  const usage = { totals: { runs: 8, failed: 2 }, daily: [{ date: '2026-12-14', runs: 8, failed: 2 }] }
  assert.deepEqual(H.week(usage), { days: usage.daily, pct: '75%', tip: 'Last 7 days: 8 runs, 2 failed' })
  assert.equal(H.week({ totals: { runs: 0, failed: 0 }, daily: [] }).pct, '—')
  assert.equal(H.week(null), null)
  assert.equal(H.homeSummary(4, 1, 2), '4 agents · 1 working · 2 need you')
  assert.equal(H.homeSummary(1, 0, 0), '1 agent · 0 working')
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
  '../runRows': await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/runRows.ts'),
  '../AgentSetup': await load(`${DIR}AgentSetup.tsx`, { '../../../services/agentsLocalService': { onBox: () => false }, '../../../providers/registry': R }),
  '../AgentRailRow': await load(`${DIR}AgentRailRow.tsx`, { '../../../components/SlackConnect/useSlack': { pageHandle: () => 'varic' },
    './triggerPresentation': await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/triggerPresentation.ts') }),
  '../runsWhere': await load(`${DIR}runsWhere.tsx`),
  '../TemplateGallery/labels': await loadTs('../src/pages/DevToolsPage/AgentsLocalTab/TemplateGallery/labels.ts'),
  '../../../../services/agentsLocalService': { agentsLocalService: service, onBox: () => false },
  '../../../../components/SlackConnect/useSlack': { pageHandle: () => 'varic' },
  '../../../../utils/apiError': { extractError: (_e, f) => f },
  '../GetAgentsRunning': { GetAgentsRunning: () => null },
})
const local = (id, name, more = {}) => ({ id, name, project_id: 2, workspace_id: 1, box_id: null, provider: 'anthropic', model: 'm', instructions: '',
  tools: [], working: 0, last_turn: null, proactive: '', proactive_tz: '', ...more })

test('Home: rows grouped by where they run, flags for what needs you, bars from usage, ready-made agents with Use', async () => {
  const usage = { totals: { runs: 4, failed: 1 }, daily: [{ date: '2026-12-14', runs: 4, failed: 1 }] }
  const steps = { 77: { steps: [step(1, 'approval', '', { id: 'x', text: 'git push' })] } }
  const service = {
    usage: async () => usage, getSteps: async id => steps[id], health: async () => ({}),
    providers: async () => [{ id: 'anthropic', label: 'Anthropic', harness: 'claude' }],
    templates: async () => [{ key: 'pr-reviewer', title: 'PR reviewer', blurb: 'Reviews PRs.', category: 'github', needs: ['github'], missing: ['github'],
      provider_gap: '', inputs: [], triggers: [{ kind: 'webhook' }], try_prompt: '', setup: '' }],
  }
  const { Home, does } = await load(`${DIR}Home/index.tsx`, await homeModules(service))
  assert.equal(does({ instructions: '# **Triage** new issues. Then label them.' }), 'triage new issues', 'markdown dropped')
  assert.equal(does({ instructions: 'Fix config.json when it breaks. Then say so.' }), 'fix config.json when it breaks', 'a file name is not a sentence end')
  assert.equal(does({ instructions: 'Keep node at v20.11.1 on every box.' }), 'keep node at v20.11.1 on every box')
  assert.equal(does({ instructions: 'Watch https://status.example.com/api.v2 for outages.\nMore.' }), 'watch https://status.example.com/api.v2 for outages')
  const used = [], opened = []
  const agents = [local(1, 'Notes', { last_turn: turn('failed', { error: 'boom' }) }), local(2, 'General', { instructions: 'Answer anything.' }),
    local(3, 'Fixer', { working: 1, last_turn: turn('running', { id: 77 }) }), local(4, 'Lost', { provider: 'openai' })]
  const team = { kind: 'ready', rows: [{ id: 9, name: 'Triage', working: 0, last_turn: turn('done', { final_text: 'Labelled 4 issues' }) }], data: null }
  const h = mount(Home, { agents, triggers: [], health: { harnesses: { claude: { installed: true } } }, scope: { workspace_id: 1, box_id: null }, own: 'computer',
    workspace: 'Acme', team, triggerCount: 0, triggerFailed: false, onOpen: id => opened.push(id), onTeam() {}, onNew() {}, onTriggers() {}, onUse: k => used.push(k) })
  await h.settle()
  await h.settle()
  const said = text(h.tree)
  assert.match(said, /5 agents · 1 working · 3 need you/)
  assert.deepEqual(all(h.tree, 'Section').map(s => s.props.runs), ['cloud', 'computer'], 'in the cloud first, then this computer')
  const rows = all(h.tree, 'HomeRow').map(r => r.props.row)
  assert.deepEqual(rows.map(r => r.name), ['Triage', 'General', 'Notes', 'Fixer', 'Lost'], 'team first; General first among yours')
  const by = Object.fromEntries(rows.map(r => [r.name, r]))
  assert.equal(by.Triage.outcome, 'Last: Labelled 4 issues')
  assert.equal(by.Triage.usage, undefined, 'a team row read through the shell has no bars')
  assert.equal(by.General.builtIn, true)
  assert.equal(by.General.does, 'answer anything')
  assert.equal(by.Fixer.does, 'no instructions yet')
  assert.equal(by.General.when, 'Answers anything · only when you message it')
  assert.deepEqual(by.Notes.flag, { tone: 'danger', label: 'Failed' })
  assert.deepEqual(by.Fixer.flag, { tone: 'warning', label: 'Needs approval' })
  assert.deepEqual(by.Lost.flag, { tone: 'warning', label: 'Can’t run: no OpenAI login' })
  assert.equal(by.Notes.usage, usage)
  all(h.tree, 'HomeRow').find(r => r.props.row.name === 'Fixer').props.onOpen()
  assert.deepEqual(opened, [3])
  all(h.tree, 'ReadyMade')[0].props.onUse('pr-reviewer')
  assert.deepEqual(used, ['pr-reviewer'])
  h.unmount()
})

test('Home with nothing yet: each group is empty (it says so in one line), and ready-made agents still show', async () => {
  const { Home } = await load(`${DIR}Home/index.tsx`, await homeModules({ templates: never }))
  const h = mount(Home, { agents: [], triggers: [], health: null, scope: { workspace_id: 1, box_id: null }, own: 'computer', workspace: 'Acme',
    team: { kind: 'ready', rows: [], data: null }, triggerCount: 0, triggerFailed: false, onOpen() {}, onTeam() {}, onNew() {}, onTriggers() {}, onUse() {} })
  assert.deepEqual(all(h.tree, 'Section').map(s => [s.props.runs, s.props.empty]), [['cloud', true], ['computer', true]])
  assert.match(text(h.tree), /0 agents · 0 working/)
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
