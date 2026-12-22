// The GitHub row in Integrations: one sentence, its tone and the actions it offers, for every
// state of the workspace's connection.
// Run: npm test -w apps/frontend
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const file = join(mkdtempSync(join(tmpdir(), 'gh-row-')), 'rowState.mjs')
writeFileSync(file, transformSync(readFileSync(join(here, '../src/pages/DevToolsPage/IntegrationsTab/GitHubRow/rowState.ts'), 'utf8'), { loader: 'ts', format: 'esm' }).code)
const R = await import(file)

const repo = (full_name, extra = {}) => ({ full_name, private: false, push: true, used_by: [], problem: '', ...extra })
const host = (extra = {}) => ({
  host: 'github', label: 'GitHub', connected: true, via: 'app', login: 'cashwanikumar', connected_by: 'ash',
  state: 'valid', error: '', checked_at: null, repos_error: '', can_manage: true, app_available: true,
  repos: [repo('cashwanikumar/project-todo', { used_by: ['Todo app'] }), repo('cashwanikumar/website'), repo('acme-org/api')],
  ...extra,
})
const idle = { waiting: false, checking: false, laneOpen: false }
const view = (h, extra = {}) => R.rowView({ ...idle, host: h, ...extra })
const ids = v => v.buttons.map(b => `${b.id}:${b.variant}`)

test('not connected, admin, App configured: Connect GitHub is the one fill; the token is the quiet alternative', () => {
  const v = view(host({ connected: false, via: '', login: '', state: '', repos: [] }))
  assert.equal(v.sentence, 'Lets Varic open pull requests in your repositories.')
  assert.deepEqual(ids(v), ['token:ghost', 'connect:solid'])
  assert.equal(v.buttons[0].label, 'Use a token instead')
  assert.deepEqual(v.menu, [])
  assert.equal(v.showRepos, false)
})

test('not connected, no GitHub App on this server: "Use a token" is the only and primary action', () => {
  const v = view(host({ connected: false, app_available: false, repos: [] }))
  assert.deepEqual(ids(v), ['token:solid'])
  assert.equal(v.buttons[0].label, 'Use a token')
})

test('not connected, not an admin: asked to find one, with no button', () => {
  const v = view(host({ connected: false, can_manage: false, repos: [] }))
  assert.equal(v.sentence, 'Ask an admin to connect GitHub')
  assert.deepEqual(v.buttons, [])
  assert.deepEqual(v.menu, [])
})

test('the open token lane takes the place of the buttons', () => {
  assert.deepEqual(view(host({ connected: false, repos: [] }), { laneOpen: true }).buttons, [])
})

test('a round trip in flight says so and offers only Cancel; what GitHub waits on replaces the sentence', () => {
  const v = view(host({ connected: false, repos: [] }), { waiting: true })
  assert.equal(v.sentence, 'Waiting for GitHub. Finish in the window that opened.')
  assert.deepEqual(ids(v), ['cancel:ghost'])
  const pending = view(null, { waiting: true, detail: 'Waiting for an organization admin to approve Varic on GitHub.' })
  assert.equal(pending.sentence, 'Waiting for an organization admin to approve Varic on GitHub.')
})

test('connected with the App: who, and how many repositories; Add repositories inline, the rest in the kebab', () => {
  const v = view(host())
  assert.equal(v.sentence, 'Connected as cashwanikumar · 3 repositories')
  assert.equal(v.tone, 'ok')
  assert.deepEqual(ids(v), ['addrepos:outline'])
  assert.deepEqual(v.menu, ['check', 'addrepos', 'addorg', 'token', 'disconnect'])
  assert.equal(v.showRepos, true)
})

test('connected with a token: said so, no inline button, and the kebab offers Connect with GitHub instead', () => {
  const v = view(host({ via: 'token', repos: [repo('a/b'), repo('a/c')] }))
  assert.equal(v.sentence, 'Connected as cashwanikumar with a token · 2 repositories')
  assert.deepEqual(v.buttons, [])
  assert.deepEqual(v.menu, ['check', 'replace', 'switchapp', 'disconnect'])
  assert.equal(R.MENU_LABEL.replace, 'Replace token')
  assert.deepEqual(view(host({ via: 'token', app_available: false })).menu, ['check', 'replace', 'disconnect'])
})

test('a turned-off connection says so and offers an admin Turn on, never Connected', () => {
  const v = view(host({ enabled: false }))
  assert.equal(v.sentence, R.TURNED_OFF)
  assert.equal(v.tone, 'warn')
  assert.deepEqual(v.buttons.map(b => b.id), ['turnon'])
  assert.equal(v.showRepos, false)
  assert.deepEqual(view(host({ enabled: false, can_manage: false })).buttons, [])
})

test('a member who is not an admin reads and checks, and manages nothing', () => {
  const v = view(host({ can_manage: false }))
  assert.deepEqual(v.buttons, [])
  assert.deepEqual(v.menu, ['check'])
})

test('a refused token: one sentence and the one fix, and no repository list', () => {
  const v = view(host({ via: 'token', state: 'invalid' }))
  assert.equal(v.sentence, 'GitHub stopped accepting this token. Paste a new one.')
  assert.equal(v.tone, 'bad')
  assert.equal(v.fault, 'refused')
  assert.deepEqual(ids(v), ['paste:solid'])
  assert.equal(v.showRepos, false)
  assert.deepEqual(ids(view(host({ state: 'expired' }))), ['connect:solid'], 'an App grant is fixed by connecting again')
})

test('the card names the worst repository problem: an unreachable project repo before a missing install', () => {
  const gone = host({ repos: [repo('acme-org/api', { problem: 'install' }), repo('cashwanikumar/website', { used_by: ['Website'], problem: 'gone' })] })
  assert.equal(view(gone).sentence, 'Connected as cashwanikumar · Website can’t reach its repository')
  assert.equal(view(gone).tone, 'bad')
  const install = host({ repos: [repo('acme-org/api', { problem: 'install' })] })
  assert.equal(view(install).sentence, 'Connected as cashwanikumar · acme-org/api needs Varic installed')
  assert.equal(view(install).tone, 'warn')
})

test('a Check now in flight says so', () => {
  assert.equal(view(host(), { checking: true }).sentence, 'Checking with GitHub…')
})

test('each repository line: who uses it, or its problem and the one fix', () => {
  assert.deepEqual(R.repoLine(repo('a/b', { used_by: ['Todo app'] }), 'app', true).status, 'Used by Todo app')
  assert.equal(R.repoLine(repo('a/b'), 'app', true).status, 'Not in a project yet')
  const inst = R.repoLine(repo('acme-org/api', { problem: 'install' }), 'app', true)
  assert.deepEqual([inst.status, inst.fix, inst.fixLabel], ['Varic isn’t installed on acme-org', 'install', 'Install on acme-org'])
  const gone = R.repoLine(repo('a/site', { problem: 'gone', used_by: ['Website'] }), 'app', true)
  assert.deepEqual([gone.status, gone.fixLabel], ['Varic can’t reach this anymore. Used by Website.', 'Give access'])
  assert.equal(R.repoLine(repo('a/site', { problem: 'gone' }), 'token', true).fix, '', 'a token is widened on GitHub, not here')
  assert.equal(R.repoLine(repo('acme-org/api', { problem: 'install' }), 'app', false).fix, '', 'only an admin installs')
})

test('the disconnect confirm counts the projects and says it removes GitHub from Varic only', () => {
  const repos = [repo('a/b', { used_by: ['Todo app'] }), repo('a/c', { used_by: ['Website', 'Todo app'] })]
  assert.equal(R.projectCount(repos), 2)
  const s = R.disconnectSentence(2, 'app')
  assert.match(s, /^2 projects use it\. They keep their repository, but Varic can’t push or open pull requests until you connect again\./)
  assert.match(s, /uninstall the Varic app/)
  assert.match(R.disconnectSentence(1, 'token'), /^1 project uses it\. It keeps its repository/)
  assert.match(R.disconnectSentence(0, 'token'), /^No project uses it\. .*delete it on GitHub/)
})
