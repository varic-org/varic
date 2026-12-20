// TEAM harnesses: a team whose providers have no built-in harness (a gateway, its own model
// server) makes one, and it is shared -- every member sees it, changes it, and may make it the
// team's default. One picker (`HarnessSection`): the team page writes to its own server with the
// workspace's id.
//
// Run: node --test apps/frontend/test/team_harnesses.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { all, kind, load, mount, text, walk } from '../test-support/hook_runtime.mjs'

globalThis.window ??= globalThis
const SRC = fileURLToPath(new URL('../src/', import.meta.url))
const HARNESS = `${SRC}pages/DevToolsPage/Harness/`
const R = await load(`${SRC}providers/registry.ts`)
const SHORT = await load(`${SRC}components/ModelPicker/shortName.ts`)
const GATEWAY = R.REGISTRY.find(p => p.live_models && !p.hidden).id
const LISTED = R.REGISTRY.find(p => !p.live_models && p.builtin).id
const GW_MODEL = `${GATEWAY}/meta-llama/llama-4-maverick`

const row = (id, over = {}) => ({ id, name: id, description: '', is_builtin: false, worker_model: 'm1', review_model: 'm1',
  premap_enabled: true, arch_review_enabled: true, agent_models: {}, ...over })
const BUILTIN = row('builtin', { name: 'Built In', is_builtin: true })
const MINE = row('mine', { name: 'Private One' })
const OURS = row('ours', { name: 'Team One', team: true, worker_model: GW_MODEL, review_model: GW_MODEL })
const MODELS = [{ id: 'm1', name: 'Model One', provider: LISTED }]
const ofKind = (tree, k) => [...walk(tree)].filter(n => kind(n) === k)

const library = async props => {
  const { LibraryView } = await load(`${HARNESS}HarnessLibrary.tsx`, { '../../../providers/registry': R, '../../../components/ModelPicker/shortName': SHORT })
  return mount(LibraryView, { where: 'Acme', models: MODELS, assignedId: null, pendingId: null, busy: false, saving: false, justSaved: false,
    error: null, onPick() {}, onSave() {}, onNew() {}, onOpen() {}, onDuplicate() {}, onDelete() {}, ...props })
}

/** The one picker, mounted over a server that records what it is asked; `held` is what the
 *  workspace holds. */
async function section(props, rows = [BUILTIN, MINE, OURS], held = []) {
  const calls = []
  const devtoolsService = {
    listHarnesses: async () => ({ harnesses: rows, models: MODELS, key_sources: {} }),
    createHarness: async (_, data) => { calls.push(['create', data]); return row('new', { ...data, team: true }) },
    updateHarness: async (_, id, data) => { calls.push(['update', id, data]); return row(id, data) },
    deleteHarness: async (_, id) => { calls.push(['remove', id]) },
  }
  const { default: HarnessSection } = await load(`${HARNESS}HarnessSection.tsx`, {
    './harnessStore': await load(`${HARNESS}harnessStore.ts`, { '../../../services': { devtoolsService } }),
    '../../../services': { devtoolsService },
    '../../../components/ConnectProvider/held': { heldProviders: async () => held },
    '../../../components/ConnectProvider': { useConnectProvider: () => ({ dialog: 'LOCAL CONNECT DIALOG' }) },
    '../../../providers/registry': R, '../../../components/ModelPicker/shortName': SHORT,
  })
  const h = mount(HarnessSection, { projectId: null, workspaceId: 4, savedHarnessId: null, onAssigned() {}, ...props })
  await h.settle()
  return { h, calls, view: name => ofKind(h.tree, name)[0] }
}

test('the team’s chooser lists the built-ins and "Your team’s", and offers New harness and Duplicate', async () => {
  const team = (await library({ team: true, harnesses: [BUILTIN, OURS] })).tree
  assert.match(text(team), /Built-in/)
  assert.match(text(team), /Your team’s/)
  assert.doesNotMatch(text(team), /Yours/)
  assert.equal(all(team, 'Button', /＋ New harness/).length, 1)
  assert.deepEqual(all(team, 'Button', /^(Edit|Delete|Duplicate)$/).map(text), ['Duplicate', 'Edit', 'Duplicate', 'Delete'])
  assert.match(text(team), /every member sees it and can change it/)
  assert.match(text((await library({ team: true, harnesses: [BUILTIN] })).tree), /No team harness yet/)
  assert.match(text((await library({ harnesses: [BUILTIN, MINE] })).tree), /Yours/, 'a person’s own library is unchanged')
})

test('the team’s chooser holds the built-ins and the team’s own; a person’s holds no team harness', async () => {
  const team = await section({ team: { workspace: 'Acme' } }, undefined, [LISTED])
  assert.deepEqual(team.view('LibraryView').props.harnesses.map(h => h.id), ['builtin', 'ours'])
  assert.equal(team.view('LibraryView').props.team, true)
  const mine = await section({})
  assert.deepEqual(mine.view('LibraryView').props.harnesses.map(h => h.id), ['builtin', 'mine'])
  assert.equal(mine.view('LibraryView').props.team, false)
})

test('a team holding only what no built-in runs on is led to New harness, the built-ins folded beneath', async () => {
  const s = await section({ team: { workspace: 'Acme' } }, [BUILTIN], [GATEWAY])
  const props = s.view('LibraryView').props
  assert.equal(props.leadWithNew, true)
  const lib = await library(props)
  assert.match(text(lib.tree), /No built-in harness runs on the AI your team holds\. Make one/)
  assert.equal(all(lib.tree, 'Button', /＋ New harness/).length, 1, 'the one way in, in the panel')
  const fold = all(lib.tree, 'Button', /Built-in \(1\)/)[0]
  assert.equal(fold.props['aria-expanded'], false)
  assert.doesNotMatch(text(lib.tree), /Built In/, 'folded: its rows are not drawn')
  assert.doesNotMatch(text(lib.tree), new RegExp(R.providerLabel(GATEWAY)), 'said of what the team holds, never by a provider’s name')
  fold.props.onClick()
  await s.h.settle()
  assert.match(text((await library(s.view('LibraryView').props)).tree), /Built In/)
  // A built-in that runs on what is held, or a team harness already made: the plain list.
  assert.equal((await section({ team: { workspace: 'Acme' } }, [BUILTIN], [LISTED])).view('LibraryView').props.leadWithNew, false)
  assert.equal((await section({ team: { workspace: 'Acme' } }, undefined, [GATEWAY])).view('LibraryView').props.leadWithNew, false)
  assert.equal((await section({}, [BUILTIN])).view('LibraryView').props.leadWithNew, false, 'never on a person’s own library')
})

test('a new harness starts on what is held; with only a gateway held its roles are the person’s to pick', async () => {
  const gateway = await section({ team: { workspace: 'Acme' } }, [BUILTIN], [GATEWAY])
  gateway.view('LibraryView').props.onNew()
  await gateway.h.settle()
  const draft = gateway.view('EditorView').props.draft
  assert.deepEqual([draft.worker_model, draft.review_model], ['', ''], 'a gateway lists no model: nothing is preselected')
  const { EditorView } = await load(`${HARNESS}HarnessEditor.tsx`, { '../../../providers/registry': R, '../../../components/ModelPicker/shortName': SHORT })
  const editor = d => mount(EditorView, { ...gateway.view('EditorView').props, draft: d }).tree
  const save = tree => all(tree, 'Button', /^Save harness$/)[0]
  assert.equal(save(editor({ ...draft, name: 'Ours' })).props.disabled, true, 'not saved until each role has a model')
  assert.equal(save(editor({ ...draft, name: 'Ours', worker_model: GW_MODEL, review_model: GW_MODEL })).props.disabled, false)
  const listed = await section({ team: { workspace: 'Acme' } }, [BUILTIN], [LISTED])
  listed.view('LibraryView').props.onNew()
  await listed.h.settle()
  assert.equal(listed.view('EditorView').props.draft.worker_model, 'm1')
})

test('the first held model skips what cannot take a role, and is the catalog’s first while what is held is unknown', async () => {
  const { firstHeldModel } = await load(`${HARNESS}harnessDefs.ts`, { '../../../providers/registry': R, '../../../components/ModelPicker/shortName': SHORT })
  const models = [{ id: 'a', provider: 'x' }, { id: 'e1', provider: 'endpoint', capabilities: ['untested'] },
    { id: 'e2', provider: 'endpoint', capabilities: ['embedding'] }, { id: 'e3', provider: 'endpoint' }]
  assert.equal(firstHeldModel(models, ['endpoint']), 'e3')
  assert.equal(firstHeldModel(models, [GATEWAY]), '')
  assert.equal(firstHeldModel(models, undefined), 'a')
})

test('the team’s editor saves to the server, and a team harness is deleted only once asked', async () => {
  const s = await section({ team: { workspace: 'Acme' } })
  s.view('LibraryView').props.onOpen(OURS)
  await s.h.settle()
  const editor = s.view('EditorView').props
  assert.deepEqual(editor.scope, { workspaceId: 4 })
  assert.match(JSON.stringify(s.h.tree, (k, v) => (typeof v === 'function' ? undefined : v)), /LOCAL CONNECT DIALOG/)
  editor.onSave()
  await s.h.settle()
  assert.deepEqual(s.calls.at(-1).slice(0, 2), ['update', 'ours'])
  s.view('LibraryView').props.onDelete(OURS)
  await s.h.settle()
  assert.deepEqual(s.calls.at(-1).slice(0, 2), ['update', 'ours'], 'a team harness is everyone’s: asked first, nothing deleted yet')
  const ask = s.view('ConfirmDialog').props
  assert.deepEqual([ask.title, ask.action], ['Delete “Team One”?', 'Delete'])
  assert.match(text(ask.consequence), /deleted for everyone in Acme/)
  ask.onCancel()
  await s.h.settle()
  assert.equal(s.view('ConfirmDialog'), undefined)
  assert.equal(s.calls.some(c => c[0] === 'remove'), false, 'Cancel deletes nothing')
  s.view('LibraryView').props.onDelete(OURS)
  s.h.flush()
  s.view('ConfirmDialog').props.onConfirm()
  await s.h.settle()
  assert.deepEqual(s.calls.at(-1), ['remove', 'ours'])
  assert.equal(s.view('ConfirmDialog'), undefined, 'done: the dialog is gone')
  // A person's own harness is theirs alone: deleted at the click, as before.
  const own = await section({})
  own.view('LibraryView').props.onDelete(MINE)
  await own.h.settle()
  assert.deepEqual(own.calls.at(-1), ['remove', 'mine'])
})

test('the hosted page’s store makes a TEAM harness with the workspace’s id; a person’s own names none', async () => {
  const calls = []
  const devtoolsService = { createHarness: async (p, data) => { calls.push(data); return data }, listHarnesses: async (...a) => { calls.push(a) } }
  const { harnessStore } = await load(`${HARNESS}harnessStore.ts`, { '../../../services': { devtoolsService } })
  await harnessStore(null, 4, true).create({ name: 'Ours' })
  assert.deepEqual(calls.at(-1), { name: 'Ours', workspace_id: 4 })
  await harnessStore(null, 4).create({ name: 'Mine' })
  assert.deepEqual(calls.at(-1), { name: 'Mine' })
  await harnessStore(7, 4, true).list()
  assert.deepEqual(calls.at(-1), [7, 4])
  const settings = readFileSync(`${SRC}pages/DevToolsPage/WorkspaceSettings/index.tsx`, 'utf8')
  assert.match(settings, /<HarnessSection\s+key=\{workspace\.id\}\s+projectId=\{null\}\s+workspaceId=\{workspace\.id\}\s+team=\{groups\.mine \? undefined : \{ workspace: 'this workspace' \}\}/, 'a team workspace’s page makes TEAM harnesses; a personal one, its own')
})
