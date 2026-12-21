// Workspace settings › Branches & PRs › "Act on GitHub as Varic": one setting for every project,
// what it says about each repository, and that no project setting is left beside it.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { existsSync, readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const PAGE = '../src/pages/DevToolsPage/'
const read = (rel) => readFileSync(join(here, rel), 'utf8')
const { transformSync } = createRequire(import.meta.url)('esbuild')
const file = join(mkdtempSync(join(tmpdir(), 'github-identity-test-')), 'identityChoices.mjs')
writeFileSync(file, transformSync(read(`${PAGE}WorkspaceSettings/identityChoices.ts`), { loader: 'ts', format: 'esm' }).code)
const { outcomes, reposOf, standing } = await import(file)

const check = (state, repo = 'acme/web') => ({
  projectId: 1, repo, check: { state, reason: 'Why not.', repo, account_login: 'ada' },
})

test('both sides of the switch say who GitHub shows and who can approve, with an example', () => {
  const [on, off] = outcomes('octo')
  assert.deepEqual([on.label, off.label], ['On', 'Off'])
  assert.match(on.text, /come from Varic, so @octo can review and approve/)
  assert.match(on.example, /^Varic opened this pull request/)
  assert.match(off.text, /come from @octo\. GitHub won’t let that account approve/)
  assert.match(off.example, /^octo opened this pull request/)
  const [onUnknown, offUnknown] = outcomes('')
  assert.match(onUnknown.text, /the person who connected GitHub can/)
  assert.match(offUnknown.text, /come from your connected GitHub account\./)
  const card = read(`${PAGE}WorkspaceSettings/GitHubIdentity.tsx`)
  assert.match(card, /outcomes\(login\)\.map/, 'both are shown, whichever is chosen')
})

test('only this workspace’s repositories are asked about, each once', () => {
  const projects = [
    { id: 1, workspace_id: 7, github_repo: 'acme/web' }, { id: 2, workspace_id: 7, github_repo: 'Acme/Web' },
    { id: 3, workspace_id: 7, github_repo: '' }, { id: 4, workspace_id: 8, github_repo: 'other/x' },
  ]
  assert.deepEqual(reposOf(projects, 7).map(p => p.id), [1])
})

test('everything ready is one line, and no repositories is none', () => {
  assert.deepEqual(standing([check('ready')]), { ok: true, summary: 'Ready on your repository', problems: [], noRepo: false })
  assert.equal(standing([check('ready'), check('ready', 'acme/api')]).summary, 'Ready on all 2 repositories')
  assert.deepEqual(standing([]), { ok: false, summary: 'No project here uses GitHub yet. This applies once one does.', problems: [], noRepo: true })
})

test('only the repositories in the way are listed, and only a missing install offers Install', () => {
  const now = standing([check('ready'), check('not_installed', 'acme/a'), check('no_push', 'acme/b'),
    { projectId: 9, repo: 'acme/c', check: null }])
  assert.equal(now.summary, '3 of 4 repositories still use your connected account')
  assert.deepEqual(now.problems.map(p => [p.repo, p.text, p.install]), [
    ['acme/a', 'Not installed', true], ['acme/b', 'Why not.', false], ['acme/c', 'Couldn’t check', false],
  ])
})

test('a server without the App is said once, not per repository', () => {
  const now = standing([check('not_configured'), check('not_configured', 'acme/api')])
  assert.deepEqual([now.problems, now.summary], [[], 'Why not. Your connected account is used.'])
})

test('it is chosen in workspace settings only, by admins, and not for a workspace on this computer', () => {
  const page = read(`${PAGE}WorkspaceSettings/index.tsx`)
  assert.match(page, /!groups\.mine && <GitHubIdentity key=\{workspace\.id\} workspaceId=\{workspace\.id\} readOnly=\{!admin\}/)
  assert.ok(!existsSync(join(here, `${PAGE}SettingsTab/ReviewIdentitySection.tsx`)))
  for (const f of ['index.tsx', 'options.ts', 'DeliverySection.tsx']) {
    assert.doesNotMatch(read(`${PAGE}SettingsTab/${f}`), /review_identity|pr_author|varic-bot|REVIEW_IDENTIT/)
  }
})

test('a delivered ticket shows why the connected account opened its pull request', () => {
  const panel = read(`${PAGE}TicketsTab/SidePanel.tsx`)
  assert.match(panel, /delivery_state === 'delivered' && ticket\.delivery_note/)
  assert.match(panel, /href=\{WORKSPACE_NAMING_HREF\}/)
})
