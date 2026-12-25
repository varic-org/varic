// A template's NEEDS card never dead-ends. The AI need says why it is missing in the words of
// where the agent runs (no "this project" for an agent with none) and offers the one fix: connect
// an AI, test your own server, or pick among the ones connected. GitHub never needs a project:
// a team workspace's agent uses the team's GitHub (Integrations), a personal one the person's own kept
// here; once connected the agent picks its own repos.
//
// Run: node --test apps/frontend/test/template_needs.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, load, mount, text, walk } from '../test-support/hook_runtime.mjs'
import { agentModels } from '../test-support/agent_picker.mjs'

const SRC = fileURLToPath(new URL('../src/', import.meta.url))
const DIR = `${SRC}pages/DevToolsPage/AgentsLocalTab/`
const navigated = []
let team = false
const connect = { connectAny: async () => true, test: async () => {}, tested: 0, dialog: null }
const { Needs } = await load(`${DIR}TemplateGallery/Needs.tsx`, {
  'react-router-dom': { useNavigate: () => to => navigated.push(to) },
  '../../../../components/ConnectProvider': { useConnectProvider: () => connect },
  '../../../../utils/cloudProjects': await load(`${SRC}utils/cloudProjects.ts`),
  '../agentScope': await load(`${DIR}agentScope.ts`),
  '../../../../services/agentsLocalService': { onBox: () => team },
  '../ConnectDialog': { ConnectDialog: function ConnectDialog() { return null } },
  '../../../../hooks/useActiveWorkspaceId': { useActiveWorkspaceId: () => 4 },
})
/** Where the open connect dialog shows, over the page: no navigation. */
const placed = m => all(m.flush(), 'ConnectDialog')[0].props.place
const WS = { workspace_id: 4, box_id: null }
const base = { needs: ['provider', 'github'], scope: WS, onRecheck() {} }
const noProject = tree => {
  assert.equal([...walk(tree)].find(n => n.props?.['aria-label'] === 'Project'), undefined)
  assert.doesNotMatch(text(tree), /project/i)
}
const row = (tree, label) => [...walk(tree)].find(n => n.props?.['data-need'] === label)

test('a project-less agent with no AI is told to connect one or test its server, never about a project', () => {
  const tree = mount(Needs, { ...base, missing: ['provider'], gap: 'none' }).tree
  const said = text(row(tree, 'provider'))
  assert.match(said, /Agents need an AI\. Connect one, or test your own server\./)
  assert.doesNotMatch(said, /project/)
  assert.equal(all(row(tree, 'provider'), 'Button', /^Connect an AI provider$/).length, 1)
})

test('a project agent with no AI runs on the AI its project chose', () => {
  const tree = mount(Needs, { ...base, scope: { project_id: 7 }, missing: ['provider'], gap: 'none' }).tree
  assert.match(text(row(tree, 'provider')), /the AI this project chose/)
})

test('a connected server whose models have not passed Test server says so and offers the test', async () => {
  let tested = 0
  connect.test = async () => { tested++ }
  const tree = mount(Needs, { ...base, missing: ['provider'], gap: 'untested' }).tree
  assert.match(text(row(tree, 'provider')), /none of its models has passed Test server/)
  assert.doesNotMatch(text(row(tree, 'provider')), /Connect an AI provider/)
  all(row(tree, 'provider'), 'Button', /^Test your server$/)[0].props.onClick()
  await Promise.resolve()
  assert.equal(tested, 1)
})

test('several AIs and none chosen: the picker is the fix, inline', () => {
  const picker = { type: 'ModelPicker', props: {} }
  const tree = mount(Needs, { ...base, missing: ['provider'], gap: 'choose', picker }).tree
  assert.match(text(row(tree, 'provider')), /Pick the one this agent runs on/)
  assert.ok([...walk(row(tree, 'provider'))].includes(picker))
})

test('GitHub for a project-less agent on this computer: Connect GitHub opens the workspace’s Integrations, never a project', () => {
  navigated.length = 0
  const m = mount(Needs, { ...base, missing: ['github'], gap: '' })
  const github = row(m.tree, 'github')
  assert.match(text(github), /Your agents here use this workspace’s GitHub\. Connect it once in Integrations\./)
  all(github, 'Button', /^Connect GitHub$/)[0].props.onClick()
  assert.deepEqual(placed(m), { title: 'Connect GitHub', section: 'github', projectId: null })
  assert.deepEqual(navigated, [])
  noProject(github)
})

test('GitHub for a team workspace’s agent: Connect GitHub opens the team’s Integrations over the page, never a project', () => {
  navigated.length = 0
  team = true
  const m = mount(Needs, { ...base, missing: ['github'], gap: '' })
  const github = row(m.tree, 'github')
  assert.match(text(github), /Your team’s agents use its GitHub/)
  all(github, 'Button', /^Connect GitHub$/)[0].props.onClick()
  assert.deepEqual(placed(m), { title: 'Connect GitHub', section: 'github', projectId: null })
  assert.deepEqual(navigated, [])
  noProject(github)
  team = false
})

test('GitHub connected: the repo picker is the fix, inline', () => {
  const repoPicker = { type: 'AgentRepos', props: {} }
  const tree = mount(Needs, { ...base, missing: ['github'], gap: '', repoPicker }).tree
  const github = row(tree, 'github')
  assert.match(text(github), /Choose the repos this agent works on/)
  assert.ok([...walk(github)].includes(repoPicker))
  assert.equal(all(github, 'Button', /^(Connect GitHub|Check again)$/).length, 0)
  noProject(github)
})

test('an agent made inside a project may still connect GitHub to that project', () => {
  navigated.length = 0
  const rechecked = []
  const m = mount(Needs, { ...base, scope: { project_id: 7 }, missing: ['github'], gap: '', onRecheck: () => rechecked.push(1) })
  all(row(m.tree, 'github'), 'Button', /^Connect GitHub$/)[0].props.onClick()
  assert.deepEqual(placed(m), { title: 'Connect GitHub', section: 'github', projectId: 7 })
  assert.deepEqual(navigated, [])
  all(m.tree, 'ConnectDialog')[0].props.onClose()
  assert.equal(placed(m), null, 'closed')
  assert.equal(rechecked.length, 1, 'closing it checks again')
})

test('Slack, a source and a tracker connect over the page too', () => {
  navigated.length = 0
  const m = mount(Needs, { ...base, needs: ['slack', 'source', 'tracker'], missing: ['slack', 'source', 'tracker'], gap: '' })
  const want = { slack: [/^Set up Slack$/, undefined], source: [/^Connect a source$/, 'sources'], tracker: [/^Connect a tracker$/, 'sources'] }
  for (const [need, [label, section]] of Object.entries(want)) {
    all(row(m.tree, need), 'Button', label)[0].props.onClick()
    assert.equal(placed(m).section, section, need)
    assert.equal(placed(m).slack, need === 'slack' ? 'computer' : undefined, need)
  }
  assert.equal(placed(m).tracker, '', 'every tracker, none named')
  assert.deepEqual(navigated, [])
})

test('a chat need is Slack or Teams: either sets it up, over the page', () => {
  navigated.length = 0
  const m = mount(Needs, { ...base, needs: ['chat'], missing: ['chat'], gap: '' })
  assert.match(text(m.tree), /Slack or Teams.*The agent talks where your team chats — Slack or Microsoft Teams\./)
  all(row(m.tree, 'chat'), 'Button', /^Set up Slack$/)[0].props.onClick()
  assert.equal(placed(m).slack, 'computer')
  all(row(m.tree, 'chat'), 'Button', /^Set up Teams$/)[0].props.onClick()
  assert.deepEqual(placed(m), { title: 'Connect Teams', section: 'teams', projectId: null })
  assert.deepEqual(navigated, [])
})

test('a Teams need sets up Teams only', () => {
  const m = mount(Needs, { ...base, needs: ['teams'], missing: ['teams'], gap: '' })
  assert.match(text(m.tree), /The agent talks through your Microsoft Teams\./)
  assert.equal(all(row(m.tree, 'teams'), 'Button', /^Set up Slack$/).length, 0)
  all(row(m.tree, 'teams'), 'Button', /^Set up Teams$/)[0].props.onClick()
  assert.deepEqual(placed(m), { title: 'Connect Teams', section: 'teams', projectId: null })
})

test('agentScope has no plane filter: a workspace\'s projects all run where it does', async () => {
  assert.equal('placeable' in await load(`${DIR}agentScope.ts`), false)
})

const TEMPLATE = { key: 'release-notes', title: 'Release notes', blurb: '', category: 'schedule', needs: ['provider', 'github'],
  missing: ['provider', 'github'], provider_gap: 'choose', inputs: [], triggers: [], try_prompt: '', setup: '' }

test('a GitHub template on a project-less agent: connect, pick repos, and it is made on them -- no project asked', async () => {
  const made = []
  let listed = 0
  const { SetupSheet } = await load(`${DIR}TemplateGallery/SetupSheet.tsx`, {
    '../../../../services/agentsLocalService': { agentsLocalService: { createFromTemplate: async body => { made.push(body); return {} } } },
    '../../../../services/devtoolsService': { devtoolsService: { listProjects: async () => { listed++; return [] } } },
  })
  const connected = { ...TEMPLATE, missing: [], provider_gap: '' }
  const h = mount(SetupSheet, { template: connected, scope: WS,
    onBack() {}, onRecheck() {}, onConnections() {}, onCreated() {} })
  await h.settle()
  let needs = all(h.tree, 'Needs')[0]
  assert.equal('runs' in needs.props, false)
  assert.deepEqual(needs.props.missing, ['github'], 'connected, but no repo chosen yet')
  assert.equal(needs.props.repoPicker.type.name, 'AgentRepos')
  assert.equal('projects' in needs.props, false)
  assert.ok(all(h.tree, 'Button', /^Create agent$/)[0].props.disabled)
  needs.props.repoPicker.props.onChange(['acme/web'])
  h.flush()
  needs = all(h.tree, 'Needs')[0]
  assert.deepEqual(needs.props.missing, [])
  all(h.tree, 'Button', /^Create agent$/)[0].props.onClick()
  await h.settle()
  assert.deepEqual(made[0].repos, ['acme/web'])
  assert.equal(made[0].workspace_id, 4)
  assert.equal('project_id' in made[0], false)
  assert.equal(listed, 0, 'no project list is ever read')
})

test('GitHub not connected: the sheet hands the card no repo picker, so it offers the connect', async () => {
  const { SetupSheet } = await load(`${DIR}TemplateGallery/SetupSheet.tsx`, {
    '../../../../services/agentsLocalService': { agentsLocalService: {} },
  })
  const h = mount(SetupSheet, { template: { ...TEMPLATE, missing: ['github'], provider_gap: '' }, scope: WS,
    onBack() {}, onRecheck() {}, onConnections() {}, onCreated() {} })
  await h.settle()
  const needs = all(h.tree, 'Needs')[0]
  assert.equal(needs.props.repoPicker, undefined)
  assert.deepEqual(needs.props.missing, ['github'])
})

test('several AIs and none chosen: the sheet’s pick is sent with the agent', async () => {
  const made = []
  const { SetupSheet } = await load(`${DIR}TemplateGallery/SetupSheet.tsx`, {
    '../../../../services/agentsLocalService': { agentsLocalService: { createFromTemplate: async body => { made.push(body); return {} } } },
    '../agentModels': await agentModels(),
  })
  const h = mount(SetupSheet, { template: TEMPLATE, scope: WS,
    onBack() {}, onRecheck() {}, onConnections() {}, onCreated() {} })
  await h.settle()
  const needs = all(h.tree, 'Needs')[0]
  assert.equal(needs.props.picker.type.name, 'ModelPicker')
  assert.deepEqual(needs.props.missing, ['provider', 'github'])
  needs.props.picker.props.onChange({ provider: 'endpoint', model: 'qwen' })
  h.flush()
  assert.deepEqual(all(h.tree, 'Needs')[0].props.missing, ['github'])
})

test('the reasoning effort picked on the sheet is the agent’s', async () => {
  const made = []
  const { SetupSheet } = await load(`${DIR}TemplateGallery/SetupSheet.tsx`, {
    '../../../../services/agentsLocalService': { agentsLocalService: { createFromTemplate: async body => { made.push(body); return {} } } },
    '../agentModels': await agentModels(),
  })
  const h = mount(SetupSheet, { template: { ...TEMPLATE, needs: ['provider'], missing: ['provider'] }, scope: WS,
    onBack() {}, onRecheck() {}, onConnections() {}, onCreated() {} })
  await h.settle()
  all(h.tree, 'Needs')[0].props.picker.props.onChange({ provider: 'openai', model: 'openai/gpt-x', effort: 'high' })
  h.flush()
  all(h.tree, 'Button', /^Create agent$/)[0].props.onClick()
  await h.settle()
  assert.deepEqual([made[0].provider, made[0].model, made[0].effort], ['openai', 'gpt-x', 'high'])
})

test('a new agent’s Model on a server none of whose models passed Test server says so and offers the test', async () => {
  let tested = 0
  const { ModelSection } = await load(`${DIR}Inspector/ModelSection.tsx`, {
    '../../../../services/agentsLocalService': { onBox: () => false },
    'react-router-dom': { useNavigate: () => () => {} },
    '../agentModels': { useAgentModelPicker: a => ({ value: a.value }) },
    '../../../../components/ConnectProvider': { useConnectProvider: () => ({ ...connect, test: async () => { tested++ } }) },
  })
  const h = mount(ModelSection, { agent: { id: 3, project_id: null, workspace_id: 4, provider: 'endpoint', model: '' }, prefill: true,
    providers: [{ id: 'endpoint', label: 'My model', harness: 'pi' }], health: {}, setup: null, checked: '', onCheck() {}, onSave: async () => true })
  await h.settle()
  assert.equal(all(h.tree, 'Needs')[0].props.title, 'No model passed Test server.')
  all(h.tree, 'Button', /^Test your server$/)[0].props.onClick()
  await h.settle()
  assert.equal(tested, 1)
})
