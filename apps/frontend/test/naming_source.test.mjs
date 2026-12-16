// Workspace settings › Branches & PRs on the desktop app: signed in to a Varic server, it reads,
// previews and saves THAT server's workspace naming (through the shell), read-only for a
// non-admin there. With no shell, not signed in or in no hosted workspace: this computer's.
//
// Run: npm test -w apps/frontend
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { load, mount, walk } from '../test-support/hook_runtime.mjs'

const ENTRY = fileURLToPath(new URL('../src/pages/DevToolsPage/WorkspaceSettings/namingSource.ts', import.meta.url))
const LOCAL = { branch_template: 'local/{slug}' }
const HOSTED = { branch_template: 'feat/{ticket}-{slug}' }

async function source({ bridge, answer }) {
  const calls = []
  const log = (name, out) => (...args) => { calls.push([name, ...args]); return Promise.resolve(out) }
  const { loadNaming } = await load(ENTRY, {
    '../../../services': { devtoolsService: {
      getNaming: log('local.get', LOCAL), saveNaming: log('local.save', LOCAL), previewNaming: log('local.preview', {}),
    } },
    '../../../services/teamService': {
      hasTeamBridge: () => bridge,
      teamService: { naming: log('team.get', answer), saveNaming: log('team.save', HOSTED), previewNaming: log('team.preview', {}) },
    },
  })
  return { loadNaming, calls }
}

const names = calls => calls.map(c => c[0])

test('no shell: this computer’s naming, as today', async () => {
  const { loadNaming, calls } = await source({ bridge: false })
  const got = await loadNaming(1)
  assert.deepEqual([got.saved, got.hosted, got.readOnly], [LOCAL, null, false])
  await got.save(LOCAL)
  await got.preview('a', 'b', 'c')
  assert.deepEqual(calls, [['local.get', 1], ['local.save', 1, LOCAL], ['local.preview', 1, 'a', 'b', 'c', undefined]])
})

test('signed in: the hosted workspace’s naming is read, previewed and saved there, never here', async () => {
  const { loadNaming, calls } = await source({ bridge: true, answer: { signedIn: true, data: HOSTED, error: '', workspace: 9, role: 'admin' } })
  const got = await loadNaming(1)
  assert.deepEqual([got.saved, got.hosted, got.readOnly], [HOSTED, 9, false])
  await got.save(HOSTED)
  await got.preview('a', 'b', 'c')
  assert.deepEqual(calls, [['team.get'], ['team.save', 9, HOSTED], ['team.preview', 9, 'a', 'b', 'c']])
})

test('not an admin of the hosted workspace: shown read-only', async () => {
  for (const role of ['member', 'viewer', '']) {
    const { loadNaming } = await source({ bridge: true, answer: { signedIn: true, data: HOSTED, error: '', workspace: 9, role } })
    assert.equal((await loadNaming(1)).readOnly, true, role)
  }
  const { loadNaming } = await source({ bridge: true, answer: { signedIn: true, data: HOSTED, error: '', workspace: 9, role: 'owner' } })
  assert.equal((await loadNaming(1)).readOnly, false)
})

test('not signed in, or in no hosted workspace: this computer’s', async () => {
  for (const answer of [{ signedIn: false, data: null, error: '', workspace: null, role: '' },
    { signedIn: true, data: null, error: 'You are in no workspace on your Varic server yet.', workspace: null, role: '' }]) {
    const { loadNaming, calls } = await source({ bridge: true, answer })
    const got = await loadNaming(1)
    assert.deepEqual([got.saved, got.hosted], [LOCAL, null], JSON.stringify(answer))
    assert.deepEqual(names(calls), ['team.get', 'local.get'])
  }
})

test('signed in but the server cannot be read: an error, never a silent fall back to this computer', async () => {
  const { loadNaming, calls } = await source({ bridge: true,
    answer: { signedIn: false, data: null, error: 'Your Varic server could not be reached.', workspace: null, role: '' } })
  await assert.rejects(loadNaming(1), /could not be reached/)
  assert.deepEqual(names(calls), ['team.get'])
})

test('a source names its workspace: the same one read again is the same, another is not', async () => {
  const hosted = await (await source({ bridge: true, answer: { signedIn: true, data: HOSTED, error: '', workspace: 9, role: 'admin' } })).loadNaming(1)
  const again = await (await source({ bridge: true, answer: { signedIn: true, data: HOSTED, error: '', workspace: 9, role: 'admin' } })).loadNaming(1)
  const other = await (await source({ bridge: true, answer: { signedIn: true, data: HOSTED, error: '', workspace: 4, role: 'admin' } })).loadNaming(1)
  const local = await (await source({ bridge: false })).loadNaming(9)
  const { sameNaming } = await load(ENTRY, { '../../../services': {}, '../../../services/teamService': {} })
  assert.equal(sameNaming(hosted, again), true)
  assert.equal(sameNaming(hosted, other), false)
  assert.equal(sameNaming(hosted, local), false, 'hosted 9 is not this computer’s workspace 9')
  assert.equal(sameNaming(null, hosted), false)
})

// ── The page: a cloud-changed read again keeps the draft of the same workspace only ─────────

const PAGE = fileURLToPath(new URL('../src/pages/DevToolsPage/WorkspaceSettings/index.tsx', import.meta.url))

async function page() {
  const { sameNaming } = await load(ENTRY, { '../../../services': {}, '../../../services/teamService': {} })
  const reads = []
  let epoch = 0
  const { default: WorkspaceSettings } = await load(PAGE, {
    'react-router-dom': { useSearchParams: () => [new URLSearchParams('')] },
    '../../../hooks/useActiveWorkspaceId': { useActiveWorkspace: () => ({ id: 1, name: 'Local', status: 'active', role: 'owner' }) },
    '../../../hooks/useCloudEpoch': { useCloudEpoch: () => epoch },
    '../../../utils/teamRows': { groupsFor: () => ({ mine: true, mineLink: false }), MINE_PATH: '' },
    './namingSource': { sameNaming, loadNaming: () => new Promise(r => reads.push(r)) },
    './NamingSection': { NamingSection: function NamingSection() { return null } },
    './MyGitHub': {}, './HarnessHolders': {}, './WorkspaceProviders': {}, './AboutApp': {},
  })
  const m = mount(WorkspaceSettings, { initialSection: 'naming' })
  const pane = () => [...walk(m.tree)].find(n => n.type?.name === 'NamingSection')
  return { m, pane, reads, bump: () => { epoch += 1; m.render() } }
}
const src = (hosted, saved) => ({ saved, hosted, key: `hosted:${hosted}`, readOnly: false, save: () => Promise.resolve(saved), preview: () => new Promise(() => {}) })

test('a read again of the same hosted workspace (a key saved under AI providers, a hand-back) keeps the half-written draft', async () => {
  const { m, pane, reads, bump } = await page()
  reads[0](src(9, HOSTED)); await m.settle()
  const typed = { ...HOSTED, branch_template: 'wip/{slug}' }
  pane().props.setDraft(typed); m.flush()
  bump(); reads[1](src(9, HOSTED)); await m.settle()
  assert.deepEqual(pane().props.draft, typed)
})

test('a switch to another hosted workspace drops the draft; a save of the old one landing late is not shown as the new one’s', async () => {
  const { m, pane, reads, bump } = await page()
  const a = src(9, HOSTED)
  reads[0](a); await m.settle()
  pane().props.setDraft({ ...HOSTED, branch_template: 'wip/{slug}' }); m.flush()
  const B = { branch_template: 'b/{slug}' }
  bump(); reads[1](src(4, B)); await m.settle()
  assert.equal(pane().props.draft, null)
  assert.equal(pane().props.source.hosted, 4)
  pane().props.onSaved({ branch_template: 'from-9' }, a); m.flush()
  assert.deepEqual([pane().props.saved, pane().props.draft], [B, null])
})
