// Local or Cloud, said once: the header's label, the place in the menu and Settings, and where
// work started here runs.
//
// Run: node --test apps/frontend/test/workspace_kind.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { all, kind, load, mount, text, walk } from '../test-support/hook_runtime.mjs'

globalThis.window ??= globalThis
const SRC = fileURLToPath(new URL('../src/', import.meta.url))
const read = rel => readFileSync(`${SRC}${rel}`, 'utf8')
const on = local => load(`${SRC}components/WorkspaceKind/index.tsx`, { '../../utils/runnerStatus': { isAppBackendHost: () => local } })
const local = await on(true)
const cloud = await on(false)
const drawn = (C, props = {}) => mount(C, props).tree

test('the label: Local on this computer, Cloud on any server page, each with its icon', () => {
  const here = drawn(local.KindBadge)
  assert.deepEqual([text(here), here.props.bg], ['Local', 'place.local'])
  const there = drawn(cloud.KindBadge)
  assert.deepEqual([text(there), there.props.bg], ['Cloud', 'place.cloud'])
  for (const [tree, icon] of [[here, 'Laptop'], [there, 'Cloud']])
    assert.equal([...walk(tree)].find(n => kind(n) === icon).props['aria-hidden'], true)
})

test('the place says the computer or the server', () => {
  assert.equal(local.placeText('local', 'ignored'), 'Local · this computer')
  assert.equal(local.placeText('cloud', 'varic.acme.com'), 'Cloud · varic.acme.com')
  assert.equal(local.placeText('cloud'), 'Cloud')
})

test('where work runs, with a tooltip a keyboard reaches, in exactly three places', () => {
  const here = drawn(local.RunsWhere)
  assert.equal(here.props.label, 'Stops when this computer sleeps or turns off.')
  assert.equal(text(all(here, 'Button')[0]), 'Runs on this computer')
  const there = drawn(cloud.RunsWhere)
  assert.equal(there.props.label, 'Shared with your team.')
  assert.equal(text(all(there, 'Button')[0]), 'Runs in the cloud')
  for (const f of ['ChatTab/composerModeRow.tsx', 'AgentsLocalTab/TurnComposer.tsx', 'TicketsTab/index.tsx'])
    assert.equal(read(`pages/DevToolsPage/${f}`).split('<RunsWhere />').length, 2, f)
})

const USER = { id: 1, email: 'a@b.co', username: 'a' }
async function switcher(isLocal, win, props = {}) {
  globalThis.window = { addEventListener() {}, removeEventListener() {}, location: { host: 'app.varic.ai' }, ...win }
  const K = isLocal ? local : cloud
  const { default: Switcher } = await load(`${SRC}components/WorkspaceSwitcher/index.tsx`, {
    'react-router-dom': { useNavigate: () => () => {}, useSearchParams: () => [new URLSearchParams(win.location?.search), () => {}] },
    '../WorkspaceKind': K, '../../design-system': { colors: {} },
    '../../utils/activeWorkspace': { WORKSPACES_CHANGED: 'x', pickActiveWorkspace: w => w[0] },
    '../../services': { devtoolsService: { listWorkspaces: async () => [{ id: 4, name: 'Acme', slug: 'acme', status: 'active' }], me: async () => USER } },
  })
  const h = mount(Switcher, { onSwitched() {}, onCreateWorkspace() {}, onJoinWorkspace() {}, ...props })
  assert.equal(h.tree, null, 'nothing until the list is read')
  await h.settle()
  return h.tree
}
const groups = tree => [...walk(tree)].filter(n => n.props.role === 'group').map(n => n.props['aria-label'])
const trigger = tree => all(tree, 'Button').find(b => /Switch workspace$/.test(b.props['aria-label'] ?? ''))

test('the switcher names the kind on its button, and groups by place, on each host', async () => {
  const mine = await switcher(true, { varic: { teamWorkspaces: async () => new Promise(() => {}) } })
  assert.equal(trigger(mine).props['aria-label'], 'Acme, Local. Switch workspace')
  assert.equal(trigger(mine).props.title, 'Acme, Local. Switch workspace')
  assert.ok(groups(mine).includes('Local · this computer'))

  const web = await switcher(false, {})
  assert.equal(trigger(web).props['aria-label'], 'Acme, Cloud. Switch workspace')
  assert.deepEqual(groups(web), ['Cloud · app.varic.ai'], 'a browser has no Local options')
  assert.doesNotMatch(text(web), /New workspace…|this computer/)

})

test('a team page in the desktop draws the button alone and asks the app for the menu under it', async () => {
  const went = []
  const team = await switcher(false, { varicCloudHandsBack: ['personal', 'menu'], location: { host: 'app.varic.ai', assign: u => went.push(u) } })
  assert.deepEqual(groups(team), [])
  trigger(team).props.onClick({ currentTarget: { getBoundingClientRect: () => ({ x: 90, y: 6, width: 200, height: 28 }) } })
  assert.deepEqual(went, ['/workspace-menu?x=90&y=6&w=200&h=28'])
})

test('over a team page the menu is the Local one: both kinds by name, the team workspace checked', async () => {
  const done = []
  const team = { origin: 'https://app.varic.ai', host: 'app.varic.ai', state: 'in', ever: true, email: 'a@b.co', workspaces: [{ id: 9, name: 'Globex', slug: 'globex', active: true, invited: false }] }
  const tree = await switcher(true, { varic: { teamWorkspaces: async () => team } }, { over: { at: { x: 90, y: 6, w: 200, h: 28 }, onDone: p => done.push(p) } })
  assert.deepEqual(groups(tree).slice(0, 1), ['Local · this computer'])
  assert.equal(trigger(tree), undefined, 'the button is the team page’s')
  const mine = [...walk(tree)].find(n => n.props.value === 'ws-4')
  assert.match(text(mine), /Acme/)
  assert.equal(mine.props['aria-checked'], false)
  mine.props.onSelect()
  ;[...walk(tree)].find(n => n.props.value === 'new-workspace').props.onSelect()
  assert.deepEqual(done, ['/this-computer', '/workspaces/new?from=cloud'])
  const group = [...walk(tree)].find(n => kind(n) === 'TeamGroup')
  assert.equal(group.props.inFront, true)
})

test('the key window says who uses the key in the card’s own words', async () => {
  const R = await load(`${SRC}providers/registry.ts`)
  const mods = { '../../providers/registry': R }
  const { ConnectDialog } = await load(`${SRC}components/ConnectProvider/ConnectDialog.tsx`, mods)
  const { HoldersRow } = await load(`${SRC}components/ConnectProvider/HoldersRow.tsx`, mods)
  const { draftHolder } = await load(`${SRC}components/ConnectProvider/holders.ts`)
  const held = { key: false, tail: '', plan: false, account: '', server: '' }
  const target = { ready: true, canEdit: true, draft: true, scope: { projectId: 0 }, reload: async () => [], held: () => held }
  const def = R.providerDef('anthropic')
  const badge = tree => [...walk(tree)].filter(n => kind(n) === 'HolderBadge').map(n => n.props.who)
  for (const [isLocal, toWorkspace, who, says] of [
    [true, true, 'mine', 'Stays on this computer.'], [false, true, 'team', 'Teammates and their agents use it.'], [true, false, 'project', 'Only this project uses it.'],
  ]) {
    const h = draftHolder(target, isLocal, toWorkspace)
    const card = mount(HoldersRow, { def, methods: ['api_key'], holders: [h], workspace: 'Acme', onChange() {} }).tree
    const win = mount(ConnectDialog, { def, workspace: 'Acme', onClose() {}, onDone() {},
      start: { who: h.who, how: 'api_key', replace: false }, lines: [{ h, ways: ['api_key'], server: '' }] }).tree
    assert.deepEqual([badge(card), badge(win)], [[who], [who]])
    assert.ok(text(win).includes(says), says)
  }
})
