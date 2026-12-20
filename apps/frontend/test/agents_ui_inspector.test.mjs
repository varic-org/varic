// The agent page's details pane (inspector): Starts when and its trigger cards, Can touch, command
// rules, the model and where it runs. The rest of the tab's views are agents_ui_views.test.mjs.
// Run: node --test apps/frontend/test/agents_ui_inspector.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, byText, load, mount, text, walk } from '../test-support/hook_runtime.mjs'
import { teamModules } from '../test-support/team_modules.mjs'
import { agentModels } from '../test-support/agent_picker.mjs'
import { fields, mountCard, renderFields } from '../test-support/trigger_card.mjs'

globalThis.window ??= globalThis
const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/AgentsLocalTab/', import.meta.url))
// The hosted app runs every project on its box; the desktop app runs them on this computer.
let box = false
const onBox = async fn => { box = true; try { return await fn() } finally { box = false } }
// How a model id reads as text is the picker's one label, the real one.
const { loadTs } = await import('../test-support/ts_bundle.mjs')
const gatewayLabels = await loadTs('../src/components/ModelPicker/gateway.ts')
const shared = (service = {}, more = {}) => ({
  '../../../components/ModelPicker/gateway': gatewayLabels,
  '../../../services/agentsLocalService': { agentsLocalService: service, onBox: () => box },
  '../../../utils/apiError': { extractError: (_e, fallback) => fallback },
  '../../../components/ConnectProvider': { useConnectProvider: () => ({ connectAny: async () => false, dialog: null }) },
  ...teamModules(),
  ...more,
})
const agent = (more = {}) => ({ id: 3, name: 'Fixer', project_id: 2, provider: 'p', model: '', effort: '', instructions: '',
  tools: ['read', 'write', 'edit', 'bash'], workdir: 'C:\\code\\todo', network: true, sandbox: true, worktree: false,
  rules: [], proactive: '', proactive_tz: '', working: 0, last_turn: null, ...more })

const NO_ISSUES = { issueTools: async () => ({ issues: false, pull_requests: false }) }
const inspectorModules = async (given = {}) => { const service = { ...NO_ISSUES, ...given }; return {
  ...shared(service),
  '../triggerPresentation': await load(`${DIR}triggerPresentation.ts`),
  '../agentOptions': await load(`${DIR}agentOptions.ts`),
  '../proactiveSchedule': await load(`${DIR}proactiveSchedule.ts`),
  '../RulesCard': await load(`${DIR}RulesCard.tsx`, shared()),
  '../NoWorker': await load(`${DIR}NoWorker.tsx`, shared()),
  '../agentScope': await load(`${DIR}agentScope.ts`),
  '../threadParts': { SCHEDULED_CHECK: 'Scheduled check' },
  '../../../../services/agentsLocalService': { agentsLocalService: service, onBox: () => box },
  '../../../../utils/apiError': { extractError: (_e, fallback) => fallback },
  '../../../../components/ModelPicker/gateway': gatewayLabels,
  '../../../../components/SlackConnect/useSlack': { pageHandle: () => 'varic' },
} }
const withSources = a => ({ sources: { ids: null, change: [] }, ...a })
const inspector = async (a, more = {}, service = {}) => {
  const { Inspector } = await load(`${DIR}Inspector/index.tsx`, await inspectorModules(service))
  return mount(Inspector, { agent: withSources(a), triggers: [], providers: [], health: null, setup: null, checked: '', workspace: 'Acme',
    onCheck() {}, onSaved() {}, onInstructions() {}, onTriggers() {}, onMemory() {}, onDelete() {}, ...more })
}
const section = async (file, name, props, service = {}) => {
  const mod = await load(`${DIR}Inspector/${file}.tsx`, await inspectorModules(service))
  const h = mount(mod[name], props)
  await h.settle()
  return h
}

const trigModules = async trig => ({ ...await inspectorModules(), '../../../../services/agentsTriggerService': { agentsTriggerService: trig },
  '../../../../components/SlackConnect/model': { handle: (s, k) => s?.bot_user || (k === 'cloud' ? 'varic' : 'varic-local') } })
const startsWhen = async (props, trig = {}) => {
  const { StartsWhen } = await load(`${DIR}Inspector/StartsWhen.tsx`, await trigModules(trig))
  const h = mount(StartsWhen, { agent: agent(), agents: [agent()], triggers: [], failed: new Set(), bot: 'varic', onTriggers() {}, onSave: async () => true,
    onChanged: async () => {}, onRun() {}, ...props })
  await h.settle()
  return h
}

test('the inspector’s trigger rows have their own names, open in place in the card, and switch on and off in place', async () => {
  const hook = id => ({ id, agent_id: 3, agent_name: 'Fixer', kind: 'webhook', enabled: id === 1, config: { prompt: 'same' } })
  const sent = []
  let changed = 0, toPage = 0
  const h = await startsWhen({ triggers: [hook(1), hook(2)], onTriggers: () => toPage++, onChanged: async () => { changed++ } },
    { update: async (id, body) => { sent.push([id, body]) } })
  const rows = all(h.tree, 'Button', /^Webhook/)
  const names = rows.map(b => b.props['aria-label'])
  assert.equal(new Set(names).size, 2, names.join(' | '))
  assert.ok(names.every(n => /trigger \d/.test(n)), names.join(' | '))
  assert.match(names[1], /, Paused$/)
  const switches = all(h.tree, 'Switch')
  assert.deepEqual(switches.map(s => s.props['aria-label']), ['Webhook for Fixer, trigger 1: same', 'Webhook for Fixer, trigger 2: same'], 'named by the trigger; on/off is its state')
  switches[1].props.onChange(true)
  h.flush()
  assert.equal(all(h.tree, 'Switch')[1].props.checked, true, 'shown on while it saves')
  await h.settle()
  assert.deepEqual(sent, [[2, { enabled: true }]])
  assert.equal(changed, 1, 'the page’s trigger list reloads')
  assert.match(text(h.tree), /You message it.*Always/)
  rows[0].props.onClick()
  h.flush()
  const open = all(h.tree, 'TriggerCard')
  assert.equal(open.length, 1)
  assert.equal(open[0].props.trigger.id, 1, 'the row opens its trigger in the card')
  assert.equal(all(h.tree, 'Button', /^Webhook/).length, 1, 'the card takes the row’s place')
  open[0].props.onClose()
  h.flush()
  assert.equal(all(h.tree, 'TriggerCard').length, 0)
  byText(h.tree, 'Button', /On the Triggers page/).props.onClick()
  assert.equal(toPage, 1)
})

test('a trigger whose last fire failed says so in danger', async () => {
  const t = { id: 7, agent_id: 3, agent_name: 'Fixer', kind: 'schedule', enabled: true, config: { days: ['mon'], time: '09:00', prompt: 'p' },
    next_fire_at: null, last_fired_at: null }
  const h = await startsWhen({ triggers: [t], failed: new Set([7]) })
  const meta = byText(h.tree, 'Text', /^Last run failed/)
  assert.equal(meta.props.color, 'danger.solid')
})

test('Add trigger lists the seven kinds, GitHub after the Slack watch, and the Scheduled check while the agent has none', async () => {
  const { KindMenu } = await load(`${DIR}Inspector/triggerKinds.tsx`, await trigModules({}))
  const items = check => all(mount(KindMenu, { bot: 'varic', check, onPick() {}, children: null }).tree, 'MenuItem').map(i => i.props.value)
  assert.deepEqual(items(false), ['schedule', 'mention', 'watch', 'github', 'match', 'router', 'webhook'])
  assert.deepEqual(items(true).slice(-1), ['check'])
  assert.equal(all((await startsWhen({})).tree, 'KindMenu')[0].props.check, true)
  assert.equal(all((await startsWhen({ agent: agent({ proactive: '0 * * * *' }) })).tree, 'KindMenu')[0].props.check, false, 'one check per agent')
})

test('picking a kind opens its card; picking the Scheduled check adds one, saved only on Add', async () => {
  const saved = []
  const h = await startsWhen({ onSave: async p => { saved.push(p); return true } })
  const menu = () => all(h.tree, 'KindMenu')[0]
  menu().props.onPick('schedule')
  h.flush()
  assert.equal(all(h.tree, 'TriggerCard')[0].props.kind, 'schedule')
  all(h.tree, 'TriggerCard')[0].props.onClose()
  h.flush()
  menu().props.onPick('check')
  h.flush()
  assert.equal(all(h.tree, 'ScheduledCheck').length, 1)
  byText(h.tree, 'Button', /^Add$/).props.onClick()
  await h.settle()
  assert.equal(saved.length, 1)
  assert.equal(saved[0].proactive, '0 9 * * *')
})

const card = async (props, trig) => mountCard({ slack: async () => ({ connected: false, listening: false, channels: [] }), ...trig },
  { agentId: 3, agents: [agent({ workspace_id: 1 })], kind: 'schedule', ...props })

test('a schedule card needs a prompt, then Add saves the same body the Triggers page would', async () => {
  const made = []
  let added = 0
  const h = await card({ onChanged: () => { added++ } }, { create: async body => { made.push(body); return { id: 9, agent_id: 3, ...body } } })
  const add = () => byText(h.tree, 'Button', /^Add$/)
  assert.equal(add().props.disabled, true)
  assert.match(text(h.tree), /Starts: Every weekday at 09:00/)
  fields(h).props.set({ prompt: 'Say hi.' })
  h.flush()
  assert.equal(add().props.disabled, false)
  add().props.onClick()
  await h.settle()
  assert.deepEqual(made[0].config.days, ['mon', 'tue', 'wed', 'thu', 'fri'])
  assert.equal(made[0].config.prompt, 'Say hi.')
  assert.equal(made[0].enabled, true)
  assert.equal(added, 1)
  assert.ok(byText(h.tree, 'Button', /^Test it$/), 'Test it is offered once it is added')
})

test('a webhook card shows its URL once after Add, and Test it opens the run', async () => {
  const runs = []
  const h = await card({ kind: 'webhook', onRun: (a, t) => runs.push([a, t]) },
    { create: async body => ({ id: 4, agent_id: 3, url: 'http://x/hook/abc', ...body }), test: async () => ({ turn_id: 77 }) })
  assert.equal(all(h.tree, 'Input').filter(i => i.props['aria-label'] === 'Webhook URL').length, 0)
  byText(h.tree, 'Button', /^Add$/).props.onClick()
  await h.settle()
  assert.equal(all(h.tree, 'Input').find(i => i.props['aria-label'] === 'Webhook URL').props.value, 'http://x/hook/abc')
  assert.match(text(h.tree), /Shown once/)
  byText(h.tree, 'Button', /^Test it$/).props.onClick()
  await h.settle()
  assert.deepEqual(runs, [[3, 77]])
})

test('a Slack card says which connection it uses and waits for it before Add', async () => {
  const h = await card({ kind: 'mention' })
  assert.equal(all(renderFields(h), 'TriggerSlackUse').length, 1)
  assert.equal(byText(h.tree, 'Button', /^Add$/).props.disabled, true)
})

test('the Scheduled check changes in Starts when and saves only when Save is pressed', async () => {
  const saved = []
  const h = await section('StartsWhen', 'StartsWhen', { agent: agent({ proactive: '0 * * * *', proactive_tz: 'UTC' }), triggers: [], bot: 'varic',
    onTriggers() {}, onSave: async p => { saved.push(p); return true } })
  byText(h.tree, 'Button', /Scheduled check/).props.onClick()
  h.flush()
  const check = all(h.tree, 'ScheduledCheck')[0]
  assert.equal(byText(h.tree, 'Button', /^Save$/).props.disabled, true)
  check.props.onChange({ proactive: '', proactive_tz: 'UTC' })
  h.flush()
  byText(h.tree, 'Button', /^Save$/).props.onClick()
  await h.settle()
  assert.deepEqual(saved, [{ proactive: '', proactive_tz: 'UTC' }])
})

test('the inspector saves a change at once as a partial PATCH, shows it while it saves, and says when it is refused', async () => {
  const sent = []
  let answer
  const service = { updateAgent: (id, patch) => { sent.push([id, patch]); return new Promise((ok, no) => { answer = { ok, no } }) } }
  const got = []
  const h = await inspector(agent({ network: true }), { onSaved: a => got.push(a) }, service)
  const save = all(h.tree, 'CanTouch')[0].props.onSave
  const done = save({ network: false })
  await h.settle()
  assert.deepEqual(sent, [[3, { network: false }]])
  assert.equal(all(h.tree, 'CanTouch')[0].props.agent.network, false, 'shown while it saves')
  answer.ok({ ...agent(), network: false })
  assert.equal(await done, true)
  assert.equal(got[0].network, false)
  const refused = save({ network: true })
  await h.settle()
  answer.no(new Error('no'))
  assert.equal(await refused, false)
  h.flush()
  assert.equal(all(h.tree, 'CanTouch')[0].props.agent.network, true, 'the parent’s agent again once the call settles')
  assert.match(text(h.tree), /Could not save Internet access\. Try again\./, 'names the setting that went back')
  assert.equal(byText((await inspector(agent({ name: 'General' }))).tree, 'Button', /Delete agent/), undefined, 'the built-in agent stays')
})

test('two quick saves of one setting: sent in order, the newest shows throughout, and the last click wins', async () => {
  const sent = [], answers = []
  const service = { updateAgent: (id, patch) => { sent.push(patch); return new Promise((ok, no) => answers.push({ ok, no })) } }
  const { Inspector } = await load(`${DIR}Inspector/index.tsx`, await inspectorModules(service))
  // The parent keeps what the server answered, as the tab does.
  const props = { agent: withSources(agent({ network: true })), triggers: [], providers: [], health: null, setup: null, checked: '', workspace: 'Acme',
    onSaved: a => { props.agent = withSources(a) }, onCheck() {}, onInstructions() {}, onTriggers() {}, onMemory() {}, onDelete() {} }
  const h = mount(Inspector, props)
  const save = all(h.tree, 'CanTouch')[0].props.onSave
  const shown = () => all(h.tree, 'CanTouch')[0].props.agent.network
  const off = save({ network: false })
  const on = save({ network: true })
  await h.settle()
  assert.deepEqual(sent, [{ network: false }], 'the second waits for the first')
  assert.equal(shown(), true, 'the newest click shows')
  answers[0].ok({ ...agent(), network: false })
  await off
  h.render()
  await h.settle()
  assert.equal(props.agent.network, false)
  assert.equal(shown(), true, 'the first answer does not flicker it back')
  assert.deepEqual(sent, [{ network: false }, { network: true }])
  answers[1].ok({ ...agent(), network: true })
  assert.equal(await on, true)
  h.render()
  await h.settle()
  assert.equal(shown(), true)
  assert.equal(props.agent.network, true, 'the server ends on the last click')
})

test('Can touch: every switch is named by its row and saves its own field; sandbox off takes Browser with it', async () => {
  const saved = []
  const h = await section('CanTouch', 'CanTouch', { agent: agent({ tools: ['read', 'ls', 'find', 'grep', 'browser'], rules: [], approvals: 'ask' }),
    ready: true, onSave: async p => { saved.push(p); return true }, onCheck() {} }, { browserStatus: async () => ({ state: 'ready', message: 'Ready.' }) })
  const toggles = Object.fromEntries(all(h.tree, 'Toggle').map(t => [t.props.label, t]))
  assert.deepEqual(Object.keys(toggles), ['Read files', 'Search', 'Edit files', 'Run commands', 'Browser', 'Web', 'Internet access', 'Run in a sandbox', 'Own worktree per chat'])
  const { Toggle } = await load(`${DIR}Inspector/parts.tsx`)
  const sw = all(mount(Toggle, { label: 'Internet access', checked: true, onChange() {} }).tree, 'Switch')[0]
  assert.equal(sw.props['aria-label'], 'Internet access')
  toggles['Internet access'].props.onChange(false)
  toggles['Edit files'].props.onChange(true)
  toggles['Run in a sandbox'].props.onChange(false)
  assert.deepEqual(saved[0], { network: false, tools: ['read', 'ls', 'find', 'grep', 'browser'] })
  assert.deepEqual(saved[1].tools.slice(-2), ['write', 'edit'])
  assert.deepEqual(saved[2], { sandbox: false, tools: ['read', 'ls', 'find', 'grep'] })
  const seg = [...walk(h.tree)].find(n => n.props['aria-label'] === 'Before risky steps' && n.props.items)
  seg.props.onChange('all')
  assert.deepEqual(saved[3], { approvals: 'all' })
  const noProject = await section('CanTouch', 'CanTouch', { agent: agent({ project_id: null, rules: [] }), ready: true, onSave: async () => true, onCheck() {} })
  assert.equal(all(noProject.tree, 'Toggle').some(t => t.props.label === 'Own worktree per chat'), false)
})

test('Can touch: Web needs Internet access, and turning Internet off takes Web with it', async () => {
  const saved = []
  const props = more => ({ agent: agent({ rules: [], approvals: 'ask', ...more }), ready: true, onSave: async p => { saved.push(p); return true }, onCheck() {} })
  const web = async more => {
    const h = await section('CanTouch', 'CanTouch', props(more))
    return Object.fromEntries(all(h.tree, 'Toggle').map(t => [t.props.label, t]))
  }
  const off = await web({ network: false, tools: ['read', 'web'] })
  assert.equal(off.Web.props.disabled, true)
  assert.equal(off.Web.props.checked, false)
  assert.equal(off.Web.props.note, 'Requires Internet access.')
  const on = await web({ tools: ['read', 'web'] })
  assert.equal(on.Web.props.checked, true)
  on['Internet access'].props.onChange(false)
  assert.deepEqual(saved.pop(), { network: false, tools: ['read'] })
  on['Internet access'].props.onChange(true)
  assert.deepEqual(saved.pop(), { network: true }, 'Internet back on does not turn Web back on')
  const plain = await web({ tools: ['read'] })
  plain.Web.props.onChange(true)
  assert.deepEqual(saved.pop(), { tools: ['read', 'web'] })
})

test('Can touch warns once when a wanted sandbox is not ready and sets it up from there', async () => {
  const risky = agent({ rules: [] })
  const warn = async ready => {
    const { tree } = await section('CanTouch', 'CanTouch', { agent: risky, ready, onSave: async () => true, onCheck() {} })
    return all(tree, 'Needs').map(n => `${n.props.title} ${text(n)}`).join()
  }
  assert.match(await warn(false), /^Not sandboxed yet\. It can change files and run commands in todo with your access\.Set up sandbox$/)
  assert.doesNotMatch(await warn(true), /Not sandboxed yet/)
  assert.doesNotMatch(await warn(null), /Not sandboxed yet/)
})

test('command rules say they can be worked around and the sandbox is the wall', async () => {
  const { CommandRules } = await load(`${DIR}Inspector/CommandRules.tsx`, await inspectorModules())
  const h = mount(CommandRules, { rules: [], onSave: async () => true })
  byText(h.tree, 'Button', /Command rules/).props.onClick()
  h.flush()
  assert.match(text(h.tree), /match commands as written, so an agent can get around them; the sandbox is what keeps it in\./)
})

test('a command rule is added at Ask, its action changes and it is removed, each saved', async () => {
  const saved = []
  const { CommandRules } = await load(`${DIR}Inspector/CommandRules.tsx`, await inspectorModules())
  const h = mount(CommandRules, { rules: [{ pattern: 'git push*', action: 'ask' }], onSave: async r => { saved.push(r); return true } })
  byText(h.tree, 'Button', /Command rules/).props.onClick()
  h.flush()
  byText(h.tree, 'Button', /\+ Add rule/).props.onClick()
  h.flush()
  all(h.tree, 'Input')[0].props.onChange({ target: { value: ' npm publish* ' } })
  h.flush()
  byText(h.tree, 'Button', /^Add$/).props.onClick()
  await h.settle()
  assert.deepEqual(saved[0], [{ pattern: 'git push*', action: 'ask' }, { pattern: 'npm publish*', action: 'ask' }])
  all(h.tree, 'SegmentedControl')[0].props.onChange('block')
  ;[...walk(h.tree)].find(n => n.props['aria-label'] === 'Remove rule git push*').props.onClick()
  assert.deepEqual(saved.slice(1), [[{ pattern: 'git push*', action: 'block' }], []])
})

test('the inspector: Edit opens the instructions; where it runs follows the workspace, never a per-agent fact', async () => {
  const opened = []
  const { tree } = await inspector(agent({ network: false, instructions: 'Review every PR.' }), { onInstructions: () => opened.push(1) })
  assert.match(text(tree), /Starts only when you message it\. Can edit files and run commands, no internet, in a sandbox\./)
  byText(tree, 'Button', /^Edit$/).props.onClick()
  assert.deepEqual(opened, [1])
  const props = { agent: agent(), onSave: async () => true }
  assert.equal(text((await section('RunsOn', 'RunsOn', props)).tree), '', 'a personal project’s agent runs here: nothing to say')
  const loose = { agent: agent({ project_id: null, workspace_id: 1 }), onSave: async () => true }
  assert.equal(text((await section('RunsOn', 'RunsOn', loose)).tree), '', 'a personal agent with no project runs here too: nothing to pick')
  const team = await onBox(() => section('RunsOn', 'RunsOn', props))
  assert.equal(text(team.tree), 'On its project’s worker.')
  assert.equal(all(team.tree, 'HelpPopover').length, 0)
})

test('the model picks in the shared picker and saves at once; a missing login names its fix', async () => {
  const saved = []
  const mods = { ...(await inspectorModules()), '../agentModels': { useAgentModelPicker: a => ({ value: a.value, onChange: sel => a.onChange({ ...a.value, ...sel }) }) },
    '../AgentSetup': await load(`${DIR}AgentSetup.tsx`, { ...shared(), '../../../components/ConnectProvider': { useConnectProvider: () => ({ connect: async () => {}, connectAny: async () => {}, dialog: null }) } }),
    'react-router-dom': { useNavigate: () => () => {} },
    '../../../../components/ConnectProvider': { useConnectProvider: () => ({ connectAny: async () => {}, dialog: null }) } }
  const { ModelSection } = await load(`${DIR}Inspector/ModelSection.tsx`, mods)
  const props = { agent: agent({ provider: 'p', model: 'm1' }), providers: [{ id: 'p', label: 'Claude', harness: 'claude' }], health: null, checked: '', onCheck() {},
    onSave: async p => { saved.push(p); return true } }
  const tree = mount(ModelSection, { ...props, setup: null }).tree
  all(tree, 'ModelPicker')[0].props.onChange({ model: 'm2', effort: 'high' })
  assert.deepEqual(saved, [{ provider: 'p', model: 'm2', effort: 'high' }])
  const login = mount(ModelSection, { ...props, setup: { kind: 'login', provider: 'Claude' } }).tree
  const card = all(login, 'AgentSetup')[0]
  assert.ok(card, 'a missing login shows its card in Model')
  const { AgentSetup } = mods['../AgentSetup']
  assert.ok(byText(mount(AgentSetup, card.props).tree, 'Button', /^Connect Claude$/))
})

test('in a new agent’s setup the inspector has no Instructions (the center edits them) and its model starts on one ready here', async () => {
  const setup = await inspector(agent(), { isNew: true })
  assert.equal(all(setup.tree, 'Section').some(s => s.props.title === 'Instructions'), false)
  assert.equal(all(setup.tree, 'ModelSection')[0].props.prefill, true)
  const page = await inspector(agent())
  assert.ok(all(page.tree, 'Section').some(s => s.props.title === 'Instructions'))
  assert.ok(!all(page.tree, 'ModelSection')[0].props.prefill, 'an older agent with none keeps saying so')
  const asked = []
  const mods = { ...(await inspectorModules()), '../agentModels': { useAgentModelPicker: a => { asked.push(a.prefill); return { value: a.value } } },
    'react-router-dom': { useNavigate: () => () => {} },
    '../../../../components/ConnectProvider': { useConnectProvider: () => ({ connectAny: async () => {}, dialog: null }) } }
  const { ModelSection } = await load(`${DIR}Inspector/ModelSection.tsx`, mods)
  const providers = [{ id: 'p', label: 'Claude', harness: 'claude' }, { id: 'q', label: 'Codex', harness: 'codex' }]
  const health = { harnesses: { claude: { installed: true }, codex: { installed: false } } }
  const props = { agent: agent({ provider: '', model: '' }), providers, health, setup: null, checked: '', onCheck() {}, onSave: async () => true }
  mount(ModelSection, { ...props, prefill: true })
  assert.deepEqual([asked[0]('p'), asked[0]('q'), asked[0]('x')], [true, false, false], 'a login here and its CLI installed')
  mount(ModelSection, props)
  assert.equal(asked[1], undefined)
})

test('Works on moves an untouched agent to a project of its workspace, or off one; a used one shows it read only', async () => {
  const saved = []
  const projects = [{ id: 2, name: 'Shop', workspace_id: 4 }, { id: 5, name: 'Site', workspace_id: 4 },
    { id: 6, name: 'Other', workspace_id: 9 }]
  const { WorksOn } = await load(`${DIR}Inspector/WorksOn.tsx`, { ...(await inspectorModules()),
    '../../../../services/devtoolsService': { devtoolsService: { listProjects: async () => projects } } })
  const draw = async props => { const h = mount(WorksOn, { onSave: p => saved.push(p), ...props }); await h.settle(); return h.tree }
  const free = all(await draw({ agent: agent({ project_id: null, workspace_id: 4, workdir: '' }), untouched: true }), 'OptionSelect')[0]
  assert.deepEqual(free.props.items.map(i => i.label), ['Its own folder', 'Project · Shop', 'Project · Site'], 'only this workspace’s projects')
  free.props.onValueChange('project:2')
  const inShop = all(await draw({ agent: agent({ project_id: 2, workspace_id: 4, workdir: '' }), untouched: true }), 'OptionSelect')[0]
  assert.equal(inShop.props.value, 'project:2')
  inShop.props.onValueChange('')
  assert.deepEqual(saved, [{ project_id: 2 }, { project_id: null, workdir: '' }])
  const used = await draw({ agent: agent({ project_id: 2, workspace_id: 4, workdir: '' }), untouched: false })
  assert.equal(all(used, 'OptionSelect').length, 0)
  assert.match(text(used), /Its project’s repo/)
})

test('a new trigger’s Test it draft stays out of the list while its card is open; Add brings it in', async () => {
  const hook = (id, enabled) => ({ id, agent_id: 3, agent_name: 'Fixer', kind: 'webhook', enabled, config: { prompt: 'p' } })
  const h = await startsWhen({ triggers: [hook(1, true), hook(8, false)] })
  all(h.tree, 'KindMenu')[0].props.onPick('webhook')
  h.flush()
  const rows = () => all(h.tree, 'Button', /^Webhook/).map(b => b.props['aria-label'])
  all(h.tree, 'TriggerCard')[0].props.onDraft(8, true)
  h.flush()
  assert.equal(rows().length, 1, 'the paused draft is not a row')
  assert.ok(rows().every(n => /trigger 1/.test(n)))
  all(h.tree, 'TriggerCard')[0].props.onDraft(8, false)
  h.flush()
  assert.equal(rows().length, 2, 'added: it is a trigger now')
})

test('a new trigger card reports its Test it draft, and that Add made it a trigger', async () => {
  const seen = []
  const h = await card({ kind: 'webhook', onDraft: (id, on) => seen.push([id, on]) },
    { create: async body => ({ id: 8, agent_id: 3, ...body }), update: async (id, body) => ({ id, agent_id: 3, ...body }), test: async () => ({ turn_id: 1 }) })
  byText(h.tree, 'Button', /^Test it$/).props.onClick()
  await h.settle()
  byText(h.tree, 'Button', /^Add$/).props.onClick()
  await h.settle()
  assert.deepEqual(seen, [[8, true], [8, false]])
})

test('the summary says when an agent can search the web', async () => {
  const { canLine } = await load(`${DIR}Inspector/summary.ts`, { '../agentOptions': await load(`${DIR}agentOptions.ts`) })
  const tools = ['read', 'ls', 'find', 'grep']
  assert.equal(canLine({ tools: [...tools, 'web'], network: true, sandbox: true }), 'Can read and search, with internet and web search, in a sandbox.')
  assert.equal(canLine({ tools, network: true, sandbox: true }), 'Can read and search, with internet, in a sandbox.')
  assert.equal(canLine({ tools: [...tools, 'web'], network: false, sandbox: true }), 'Can read and search, no internet, in a sandbox.')
})

test('the summary names every tool that writes or acts', async () => {
  const { canLine } = await load(`${DIR}Inspector/summary.ts`, { '../agentOptions': await load(`${DIR}agentOptions.ts`) })
  const says = (tool, more) => canLine({ tools: ['read', 'ls', 'find', tool], network: true, sandbox: true, ...more })
  for (const [tool, words] of Object.entries({ write: 'edit files', edit: 'edit files', bash: 'run commands', powershell: 'run commands',
    browser: 'use a web browser', web: 'web search', issues: 'create tickets and open pull requests' }))
    assert.match(says(tool), new RegExp(words), tool)
  assert.doesNotMatch(says('browser', { sandbox: false }), /browser/, 'it needs a sandbox to run')
})

test('Can touch: Tickets & pull requests shows only what the workspace can give, and saves the issues tool', async () => {
  const saved = []
  const props = { agent: agent({ project_id: null, rules: [], approvals: 'ask', tools: ['read'] }), ready: true,
    onSave: async p => { saved.push(p); return true }, onCheck() {} }
  const labels = h => all(h.tree, 'Toggle').map(t => t.props.label)
  const none = await section('CanTouch', 'CanTouch', props)
  assert.equal(labels(none).includes('Tickets & pull requests'), false, 'no capability: no switch, never a stub')
  const h = await section('CanTouch', 'CanTouch', props, { issueTools: async () => ({ issues: false, pull_requests: true }) })
  const sw = all(h.tree, 'Toggle').find(t => t.props.label === 'Tickets & pull requests')
  assert.equal(sw.props.note, 'Open pull request')
  assert.equal(sw.props.checked, false)
  sw.props.onChange(true)
  assert.deepEqual(saved.pop(), { tools: ['read', 'issues'] })
  const both = await section('CanTouch', 'CanTouch', props, { issueTools: async () => ({ issues: true, pull_requests: true }) })
  assert.equal(all(both.tree, 'Toggle').find(t => t.props.label === 'Tickets & pull requests').props.note, 'Create ticket · Open pull request')
})
