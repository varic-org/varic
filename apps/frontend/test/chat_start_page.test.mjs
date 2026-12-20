// The workspace AI Chat's start page: one connect, shown only once the read says nothing is
// connected, so a connected workspace never sees it flash.
//
// Run: node --test apps/frontend/test/chat_start_page.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { all, kind, load, mount, text, walk } from '../test-support/hook_runtime.mjs'

const SRC = fileURLToPath(new URL('../src/', import.meta.url))
const CHAT = `${SRC}pages/DevToolsPage/ChatTab/`
const read = f => readFileSync(`${CHAT}${f}`, 'utf8')
const { aiStateOf } = await load(`${CHAT}aiState.ts`)

test('the chat knows nothing until this scope has answered; a failed read is not "none"', () => {
  assert.equal(aiStateOf(null, true), 'loading')
  assert.equal(aiStateOf([], false), 'loading', 'the scope just left does not answer for this one')
  assert.equal(aiStateOf(undefined, true), 'unknown')
  assert.equal(aiStateOf([], true), 'none')
  assert.equal(aiStateOf(['endpoint'], true), 'ready')
})

async function start(where, { role = 'owner', projects = [], alone = true } = {}) {
  const went = []
  const mods = {
    'react-router-dom': { useNavigate: () => (to, o) => went.push([to, o?.state]) },
    '../../../components/TeamNudge/store': { useNudges: () => ({ alone }) },
    '../../../components/WorkspaceSwitcher': { NEW_CLOUD_WORKSPACE_PATH: '/workspaces/new?kind=team' },
    '../../../components/WorkspaceKind': { kindHere: () => where },
    '../../../hooks/useActiveWorkspaceId': { useActiveWorkspace: () => ({ id: 4, name: 'Acme', role }) },
    '../../../services': { devtoolsService: { listProjects: async () => projects } },
    '../../../utils/deepLink': await load(`${SRC}utils/deepLink.ts`),
    '../tabs': await load(`${SRC}pages/DevToolsPage/tabs.ts`),
    '../../../design-system': { colors: {} },
  }
  return { ...(await load(`${CHAT}StartHere.tsx`, mods)), ...(await load(`${CHAT}EmptyState.tsx`, mods)), went }
}
const rows = tree => [...walk(tree)].filter(n => kind(n) === 'Row').map(n => n.props)

test('loading draws no button; nothing connected draws the one connect', async () => {
  const { StartHere } = await start('local')
  const wait = mount(StartHere, { loading: true, onConnect() {} }).tree
  assert.equal(all(wait, 'Button').length, 0)
  assert.equal(all(wait, 'Skeleton').length, 2)
  let asked = 0
  const page = mount(StartHere, { loading: false, onConnect: () => { asked += 1 } }).tree
  const [connect, ...more] = all(page, 'Button')
  assert.equal(more.length, 0, 'the rows hold their own')
  connect.props.onClick()
  assert.deepEqual([text(connect), asked], ['Connect an AI provider', 1])
})

test('Local: a folder, then a team for someone without one; Cloud: a repo, then Invite for those who may', async () => {
  const here = await start('local')
  const mine = mount(here.StartHere, { loading: false, onConnect() {} }).tree
  assert.match(text(mine), /This is a local workspace\. It runs on this computer, and you don’t need an account\./)
  rows(mine).forEach(r => r.onAction())
  assert.deepEqual(here.went, [['/devtools/projects', { newProject: true }], ['/workspaces/new?kind=team', undefined]])
  const teamed = await start('local', { alone: false })
  assert.deepEqual(rows(mount(teamed.StartHere, { loading: false, onConnect() {} }).tree).map(r => r.title), ['Add a project'])

  const there = await start('cloud')
  const team = mount(there.StartHere, { loading: false, onConnect() {} }).tree
  assert.match(text(team), /This is a cloud workspace\./)
  assert.match(text(team), /One API key\. Everyone in Acme uses it\./)
  rows(team)[1].onAction()
  assert.deepEqual(there.went, [['/devtools?tab=team&section=teams', undefined]])
  const member = await start('cloud', { role: 'member' })
  assert.deepEqual(rows(mount(member.StartHere, { loading: false, onConnect() {} }).tree).map(r => r.title), ['Add a project'])
})

test('connected: "Ask anything", and a project to add or open; unread: today’s words', async () => {
  const none = await start('local')
  const line = mount(none.ReadyLine)
  assert.equal(text(line.tree), 'Answered from what you connect and the files you upload.', 'no claim before the count')
  await line.settle()
  assert.equal(text(line.tree), 'Answered from what you connect and the files you upload. Add a project to ask about your code.')
  const some = mount((await start('local', { projects: [{ id: 1 }] })).ReadyLine)
  await some.settle()
  assert.match(text(some.tree), /Open a project to ask about your code\./)

  const base = { readOnly: false, conversationId: null, isGeneral: true, modeChips: [], mode: null, setMode() {}, onConnect() {} }
  const at = ai => mount(none.ChatEmptyState, { ...base, ai }).tree
  assert.equal(kind(at('loading')), 'StartHere')
  assert.equal(kind(at('none')), 'StartHere')
  assert.match(text(at('unknown')), /Ask anythingAnswered from your code/)
  assert.ok([...walk(at('ready'))].some(n => kind(n) === 'ReadyLine'))
})

test('only the workspace’s own chat with nothing said gets it, and the composer drops its second connect', () => {
  const shell = read('shell.tsx')
  assert.match(shell, /const start = isGeneral && isWorkspaceScope\(scope\) && conversationId === null && chatEmpty && !readOnly/)
  assert.match(shell, /ai=\{start \? aiState : 'unknown'\}/)
  assert.match(shell, /startPage=\{start && aiState === 'none'\}/)
  assert.match(read('Composer.tsx'), /\{!startPage && renderSendBlock\(/)
})
