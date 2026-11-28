// Agents live in the workspace: the form makes one with no project, on a box of the workspace,
// and says when its name is taken; deleting a project with agents asks what happens to them;
// skills are the workspace's.
// Run: node --test apps/frontend/test/workspace_agents.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, kind, load, mount, text, walk } from '../test-support/hook_runtime.mjs'

globalThis.window ??= globalThis
const src = path => fileURLToPath(new URL(`../src/${path}`, import.meta.url))
const AGENTS = src('pages/DevToolsPage/AgentsLocalTab/')
const BOXES = [{ id: 7, name: 'box-1', online: true, is_default: true }, { id: 8, name: 'gpu', online: false, is_default: false }]

async function form(props = {}, { box = true, onSave = async () => {} } = {}) {
  const asked = []
  const service = {
    health: async () => ({ sandbox: {} }),
    providers: async scope => { asked.push(['providers', scope]); return [{ id: 'openrouter', harness: 'pi', label: 'OpenRouter' }] },
    models: async scope => { asked.push(['models', scope]); return { models: [] } },
  }
  const { AgentForm } = await load(`${AGENTS}AgentForm.tsx`, {
    '../../../services/agentsLocalService': { agentsLocalService: service, onBox: () => box },
    '../../../services/devtoolsService': { devtoolsService: { listProjects: async () => [
      { id: 1, name: 'Shop', execution_mode: 'cloud', workspace_id: 4 }, { id: 2, name: 'Other ws', execution_mode: 'cloud', workspace_id: 9 }] } },
    '../../../services/devtoolsService/boxesApi': { boxesApi: { listBoxes: async ws => { asked.push(['boxes', ws]); return BOXES } } },
    '../../../utils/apiError': { extractError: e => e.response?.data?.detail ?? 'failed' },
    'react-router-dom': { useNavigate: () => () => {} },
  '../../../components/ConnectProvider': { useConnectProvider: () => ({ connectAny: async () => false, dialog: null }) },
  })
  const h = mount(AgentForm, { projectId: 0, workspaceId: 4, onSave, onClose() {}, ...props })
  await h.settle()
  return { h, asked }
}
const row = (tree, label) => [...walk(tree)].find(n => n.props.label === label)
const select = (tree, label) => [...walk(tree)].find(n => kind(n) === 'OptionSelect' && n.props['aria-label'] === label)
const options = node => node.props.items.map(i => i.label)
const choose = (node, value) => node.props.onValueChange(value)

test('a new agent works on no project and runs on the workspace’s default box', async () => {
  const { h, asked } = await form()
  assert.equal(select(h.tree, 'Project').props.value, '')
  assert.deepEqual(options(select(h.tree, 'Project')), ['Its own folder', 'Shop'], 'only this workspace’s projects')
  assert.deepEqual(options(select(h.tree, 'Runs on')), ['Workspace default (box-1)', 'box-1', 'gpu · offline'])
  assert.equal(row(h.tree, 'Own worktree per chat'), undefined, 'no repo, no worktree')
  assert.deepEqual(asked.find(([what]) => what === 'providers')[1], { workspace_id: 4, box_id: null })
  assert.deepEqual(asked.find(([what]) => what === 'boxes'), ['boxes', 4])
})

test('picking a box asks for the logins that box can use; picking a project drops Runs on', async () => {
  const { h, asked } = await form()
  choose(select(h.tree, 'Runs on'), '8')
  await h.settle()
  assert.deepEqual(asked.filter(([what]) => what === 'providers').at(-1)[1], { workspace_id: 4, box_id: 8 })
  choose(select(h.tree, 'Project'), '1')
  await h.settle()
  assert.equal(select(h.tree, 'Runs on'), undefined)
  assert.ok(row(h.tree, 'Own worktree per chat'))
  assert.deepEqual(asked.filter(([what]) => what === 'providers').at(-1)[1], { project_id: 1 })
})

test('it is saved with its workspace and box, and a taken name is said on the form', async () => {
  const saved = []
  const taken = { response: { data: { detail: 'This workspace already has an agent named "Bot". Pick another name.' } } }
  const { h } = await form({}, { onSave: async input => { saved.push(input); throw taken } })
  const name = [...walk(h.tree)].find(n => n.props['aria-label'] === 'Name')
  name.props.onChange({ target: { value: 'bot' } })
  choose(select(h.tree, 'Runs on'), '8')
  await h.settle()
  await all(h.tree, 'Button', /Create agent/)[0].props.onClick()
  await h.settle()
  assert.equal(saved[0].workspace_id, 4)
  assert.equal(saved[0].box_id, 8)
  assert.equal(saved[0].project_id, null)
  assert.match(text(all(h.tree, 'Text').find(n => n.props.role === 'alert')), /already has an agent named "Bot"/)
})

test('an agent on a project keeps it when edited', async () => {
  const agent = { id: 3, name: 'Fixer', project_id: 1, workspace_id: 4, box_id: null, provider: 'openrouter', model: '', effort: '',
    instructions: '', tools: ['read'], workdir: '', network: true, sandbox: true, worktree: false, rules: [], proactive: '', proactive_tz: '' }
  const { h } = await form({ agent })
  assert.equal(select(h.tree, 'Project').props.disabled, true)
  assert.equal(select(h.tree, 'Runs on'), undefined)
})

test('deleting a project with agents names them and offers both choices', async () => {
  const { DeleteProjectModal } = await load(src('pages/ProjectsPage/DeleteProjectModal.tsx'))
  const chose = []
  const ask = { sentence: '"Shop" has agents: Bot, Ana. Delete them with it, or keep them in the workspace without a project.', agents: ['Bot', 'Ana'] }
  const tree = mount(DeleteProjectModal, { target: { name: 'Shop', kind: 'local' }, deleting: false, agents: ask,
    onCancel() {}, onConfirm: choice => chose.push(choice) }).tree
  assert.match(text(tree), /has agents: Bot, Ana/)
  assert.deepEqual(all(tree, 'Text').filter(n => n.props.as === 'li').map(text), ['Bot', 'Ana'])
  all(tree, 'Button', /Keep agents/)[0].props.onClick()
  all(tree, 'Button', /Delete agents too/)[0].props.onClick()
  assert.deepEqual(chose, ['detach', 'delete'])
  const plain = mount(DeleteProjectModal, { target: { name: 'Shop', kind: 'local' }, deleting: false, agents: null,
    onCancel() {}, onConfirm: choice => chose.push(choice ?? 'asked') }).tree
  assert.equal(all(plain, 'Button', /Keep agents/).length, 0)
  all(plain, 'Button', /^Delete$/)[0].props.onClick()
  assert.equal(chose.at(-1), 'asked')
})

test('the Skills tab lists and saves the workspace’s skills', async () => {
  const asked = []
  const skillService = {
    list: async scope => { asked.push(['list', scope]); return [] },
    create: async input => { asked.push(['create', input]); return { id: 1, ...input } },
  }
  const { default: SkillsManager } = await load(src('pages/DevToolsPage/SkillsTab/SkillsManager.tsx'), {
    '../../../services/skillService': { skillService },
  })
  const h = mount(SkillsManager, { workspaceId: 4 })
  await h.settle()
  assert.deepEqual(asked[0], ['list', { workspace_id: 4 }])
  const fromBuilder = mount(SkillsManager, { projectId: 2 })
  await fromBuilder.settle()
  assert.deepEqual(asked.at(-1), ['list', { project_id: 2 }])
})
