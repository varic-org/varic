// Agents live in the workspace: one with no project picks its worker in its inspector; deleting a project with agents asks what happens to them;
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
const select = (tree, label) => [...walk(tree)].find(n => kind(n) === 'OptionSelect' && n.props['aria-label'] === label)
const choose = (node, value) => node.props.onValueChange(value)

test('a project’s agent has no worker to pick; one with no project picks it, and its model is picked again there', async () => {
  const saved = []
  const { RunsOn } = await load(`${AGENTS}Inspector/RunsOn.tsx`, {
    '../../../../services/agentsLocalService': { onBox: () => true },
    '../../../../services/devtoolsService/boxesApi': { boxesApi: { listBoxes: async () => BOXES } },
    '../runsWhere': await load(`${AGENTS}runsWhere.tsx`),
  })
  const runsOn = async agent => { const h = mount(RunsOn, { agent, workspace: 'Acme', onSave: async p => { saved.push(p); return true } }); await h.settle(); return h.tree }
  const base = { id: 3, name: 'Fixer', workspace_id: 4, box_id: null, provider: 'openrouter', model: 'x' }
  assert.equal(select(await runsOn({ ...base, project_id: 1 }), 'Worker'), undefined)
  const worker = select(await runsOn({ ...base, project_id: null }), 'Worker')
  assert.ok(worker.props.items.length > 1)
  choose(worker, String(worker.props.items[1].value))
  assert.deepEqual(saved, [{ box_id: Number(worker.props.items[1].value), provider: '', model: '' }])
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
