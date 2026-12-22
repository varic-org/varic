// Workspace settings › Branches & PRs reads, previews and saves the workspace's own backend's
// naming; a read again keeps the draft of the same workspace only.
//
// Run: npm test -w apps/frontend
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { load, mount, walk } from '../test-support/hook_runtime.mjs'

const ENTRY = fileURLToPath(new URL('../src/pages/DevToolsPage/WorkspaceSettings/namingSource.ts', import.meta.url))
const LOCAL = { branch_template: 'local/{slug}' }
const HOSTED = { branch_template: 'feat/{ticket}-{slug}' }

async function source() {
  const calls = []
  const log = (name, out) => (...args) => { calls.push([name, ...args]); return Promise.resolve(out) }
  const { loadNaming } = await load(ENTRY, {
    '../../../services': { devtoolsService: {
      getNaming: log('local.get', LOCAL), saveNaming: log('local.save', LOCAL), previewNaming: log('local.preview', {}),
    } },
  })
  return { loadNaming, calls }
}

test('the workspace’s own naming: read, saved and previewed on its backend', async () => {
  const { loadNaming, calls } = await source()
  const got = await loadNaming(1)
  assert.equal(got.saved, LOCAL)
  await got.save(LOCAL)
  await got.preview('a', 'b', 'c')
  assert.deepEqual(calls, [['local.get', 1], ['local.save', 1, LOCAL], ['local.preview', 1, 'a', 'b', 'c', undefined]])
})

// ── The page: a draft belongs to the workspace it was typed in ─────────

test('a source names its workspace: the same one read again is the same, another is not', async () => {
  const one = await (await source()).loadNaming(1)
  const again = await (await source()).loadNaming(1)
  const other = await (await source()).loadNaming(2)
  const { sameNaming } = await load(ENTRY, { '../../../services': {} })
  assert.equal(sameNaming(one, again), true)
  assert.equal(sameNaming(one, other), false)
  assert.equal(sameNaming(null, one), false)
})

const PAGE = fileURLToPath(new URL('../src/pages/DevToolsPage/WorkspaceSettings/index.tsx', import.meta.url))

async function page() {
  const { sameNaming } = await load(ENTRY, { '../../../services': {} })
  const reads = []
  let ws = 1
  const { default: WorkspaceSettings } = await load(PAGE, {
    'react-router-dom': { useSearchParams: () => [new URLSearchParams('')] },
    '../../../hooks/useActiveWorkspaceId': { useActiveWorkspace: () => ({ id: ws, name: 'Local', status: 'active', role: 'owner' }) },
    '../../../utils/teamRows': { groupsFor: () => ({ mine: true }) },
    './namingSource': { sameNaming, loadNaming: () => new Promise(r => reads.push(r)) },
    './NamingSection': { NamingSection: function NamingSection() { return null } },
    './GitHubLinkRow': {}, './WorkspaceProviders': {}, './AboutApp': {},
  })
  const m = mount(WorkspaceSettings, { initialSection: 'naming' })
  const pane = () => [...walk(m.tree)].find(n => n.type?.name === 'NamingSection')
  return { m, pane, reads, bump: () => { ws += 1; m.render() } }
}
const src = (id, saved) => ({ saved, key: String(id), save: () => Promise.resolve(saved), preview: () => new Promise(() => {}) })

test('a switch to another workspace drops the draft; a save of the old one landing late is not shown as the new one’s', async () => {
  const { m, pane, reads, bump } = await page()
  const a = src(9, HOSTED)
  reads[0](a); await m.settle()
  pane().props.setDraft({ ...HOSTED, branch_template: 'wip/{slug}' }); m.flush()
  const B = { branch_template: 'b/{slug}' }
  bump(); reads[1](src(4, B)); await m.settle()
  assert.equal(pane().props.draft, null)
  assert.equal(pane().props.source.key, '4')
  pane().props.onSaved({ branch_template: 'from-9' }, a); m.flush()
  assert.deepEqual([pane().props.saved, pane().props.draft], [B, null])
})
