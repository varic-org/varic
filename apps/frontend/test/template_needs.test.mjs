// A template's NEEDS card never dead-ends. The AI need says why it is missing in the words of
// where the agent runs (no "this project" for an agent with none) and offers the one fix: connect
// an AI, test your own server, or pick among the ones connected. GitHub never needs a project:
// a cloud agent uses the team's GitHub (Integrations), one on this computer the person's own kept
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
const connect = { connectAny: async () => true, test: async () => {}, tested: 0, dialog: null }
const { Needs } = await load(`${DIR}TemplateGallery/Needs.tsx`, {
  'react-router-dom': { useNavigate: () => to => navigated.push(to) },
  '../../../../components/ConnectProvider': { useConnectProvider: () => connect },
  '../../../../utils/cloudProjects': await load(`${SRC}utils/cloudProjects.ts`),
  '../agentScope': await load(`${DIR}agentScope.ts`),
})
const WS = { workspace_id: 4, box_id: null }
const base = { needs: ['provider', 'github'], scope: WS, runs: 'computer', onConnections() {}, onRecheck() {} }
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

test('GitHub for a project-less agent on this computer: my GitHub, pasted here, never a project', () => {
  const rechecked = []
  const tree = mount(Needs, { ...base, missing: ['github'], gap: '', onRecheck: () => rechecked.push(1) }).tree
  const github = row(tree, 'github')
  assert.match(text(github), /Connect your GitHub on this computer\. Only you use it/)
  const mine = all(github, 'MyGitHub')
  assert.equal(mine.length, 1)
  assert.deepEqual([mine[0].props.inline, mine[0].props.workspaceId], [true, 4])
  mine[0].props.onChange()
  assert.equal(rechecked.length, 1, 'once saved, the card checks again')
  noProject(github)
})

test('GitHub for a cloud agent: Connect GitHub opens the team’s Integrations, never a project', () => {
  navigated.length = 0
  const tree = mount(Needs, { ...base, runs: 'cloud', missing: ['github'], gap: '' }).tree
  const github = row(tree, 'github')
  assert.match(text(github), /Cloud agents use your team’s GitHub/)
  all(github, 'Button', /^Connect GitHub$/)[0].props.onClick()
  assert.deepEqual(navigated, ['/devtools?tab=integrations&section=github'])
  assert.equal(all(github, 'MyGitHub').length, 0)
  noProject(github)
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
  const tree = mount(Needs, { ...base, scope: { project_id: 7 }, missing: ['github'], gap: '' }).tree
  all(row(tree, 'github'), 'Button', /^Connect GitHub$/)[0].props.onClick()
  assert.deepEqual(navigated, ['/devtools?project_id=7&tab=integrations&section=github'])
})

test('the agent form offers the projects of where it runs', async () => {
  const { placeable } = await load(`${DIR}agentScope.ts`)
  const ps = [{ id: 1, workspace_id: 4, execution_mode: 'local' }, { id: 2, workspace_id: 4, execution_mode: 'cloud' },
    { id: 3, workspace_id: 5, execution_mode: 'local' }]
  assert.deepEqual(placeable(ps, 4, false).map(p => p.id), [1])
  assert.deepEqual(placeable(ps, 4, true).map(p => p.id), [2])
  assert.deepEqual(placeable(ps, 4, true, 1).map(p => p.id), [1, 2], 'an agent keeps the project it has')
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
  const h = mount(SetupSheet, { template: connected, scope: WS, runs: 'computer', workspace: 'Acme',
    onBack() {}, onRecheck() {}, onConnections() {}, onCreated() {} })
  await h.settle()
  let needs = all(h.tree, 'Needs')[0]
  assert.equal(needs.props.runs, 'computer')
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
  const h = mount(SetupSheet, { template: { ...TEMPLATE, missing: ['github'], provider_gap: '' }, scope: WS, runs: 'cloud', workspace: 'Acme',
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
  const h = mount(SetupSheet, { template: TEMPLATE, scope: WS, runs: 'computer', workspace: 'Acme',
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
  const h = mount(SetupSheet, { template: { ...TEMPLATE, needs: ['provider'], missing: ['provider'] }, scope: WS, runs: 'computer',
    workspace: 'Acme', onBack() {}, onRecheck() {}, onConnections() {}, onCreated() {} })
  await h.settle()
  all(h.tree, 'Needs')[0].props.picker.props.onChange({ provider: 'openai', model: 'openai/gpt-x', effort: 'high' })
  h.flush()
  all(h.tree, 'Button', /^Create agent$/)[0].props.onClick()
  await h.settle()
  assert.deepEqual([made[0].provider, made[0].model, made[0].effort], ['openai', 'gpt-x', 'high'])
})

test('the agent form on a server none of whose models passed Test server says so, offers the test, and makes nothing', async () => {
  let tested = 0
  const { AgentForm, UNTESTED } = await load(`${DIR}AgentForm.tsx`, {
    '../../../services/agentsLocalService': { agentsLocalService: { health: async () => ({}),
      providers: async () => [{ id: 'endpoint', label: 'My model', harness: 'pi' }] }, onBox: () => false },
    '../../../services/devtoolsService': { devtoolsService: { listProjects: async () => [] } },
    '../../../services/devtoolsService/boxesApi': { boxesApi: { listBoxes: async () => [] } },
    '../../../components/ConnectProvider': { useConnectProvider: () => ({ ...connect, test: async () => { tested++ } }) },
  })
  const h = mount(AgentForm, { projectId: 0, workspaceId: 4, workspace: 'Acme', onSave: async () => {}, onClose() {} })
  await h.settle()
  const server = all(h.tree, 'Row').find(r => r.props.label === 'Your server')
  assert.equal(server.props.desc, UNTESTED)
  all(server, 'Button', /^Test your server$/)[0].props.onClick()
  await h.settle()
  assert.equal(tested, 1)
  assert.ok(all(h.tree, 'Button', /^Create agent$/)[0].props.disabled)
})
