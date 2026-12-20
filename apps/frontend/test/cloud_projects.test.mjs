// The project-card helpers and the desktop page's doors to the Varic server
// (utils/cloudProjects.ts), plus the Home list that uses them: one workspace, one backend,
// one list.
//
// The leaf is import-free and is EXECUTED here. The wiring claims are source assertions —
// this app has no component test runner.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync, existsSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const read = (rel) => readFileSync(join(here, rel), 'utf8')
const { transformSync } = createRequire(import.meta.url)('esbuild')
const file = join(mkdtempSync(join(tmpdir(), 'cloud-projects-test-')), 'cloudProjects.mjs')
writeFileSync(file, transformSync(read('../src/utils/cloudProjects.ts'), { loader: 'ts', format: 'esm' }).code)
const C = await import(file)

// ── Home: one list ───────────────────────────────────────────────────────────────

test('the projects page draws its own backend\'s list, and nothing merged into it', () => {
  const page = read('../src/pages/ProjectsPage.tsx')
  assert.match(page, /projects\.map\(project => \(/)
  assert.match(page, /key=\{project\.id\}/)
  assert.doesNotMatch(page, /mergeProjectCards|useCloudProjects|CloudListRow|onOpenCloud|webLocal|execution_mode/)
  assert.doesNotMatch(page, /isCloudCreateAsk|CLOUD_NEW_PATH|WIZARD_ONLY_CLASS|onCloud=/)
  assert.equal(existsSync(join(here, '../src/pages/ProjectsPage/useCloudProjects.ts')), false)
  assert.equal(existsSync(join(here, '../src/pages/ProjectsPage/CloudListRow.tsx')), false)
  for (const gone of ['mergeProjectCards', 'cloudListState', 'listPending', 'isCloudCreateAsk', 'CLOUD_NEW_PATH', 'WIZARD_ONLY_CLASS', 'deleteKind', 'editValues', 'removeProject', 'renameProject']) {
    assert.equal(gone in C, false, gone)
  }
})

test('the sub-header names what a project is, and no worker', () => {
  const page = read('../src/pages/ProjectsPage.tsx')
  assert.match(page, />Code your agents and chats work on\.</)
  assert.doesNotMatch(page, /worker/)
})

test('a list that failed to load says so and offers Try again', () => {
  const page = read('../src/pages/ProjectsPage.tsx')
  assert.match(page, /const retry = \(\) => \{ setError\(null\); setLoading\(true\); fetchProjects\(\) \}/)
  assert.match(page, /<Button variant="link" onClick=\{retry\}>Try again<\/Button>/)
})

test('a change goes to this page\'s own backend, once each', () => {
  const page = read('../src/pages/ProjectsPage.tsx')
  assert.equal((page.match(/devtoolsService\.deleteProject\(/g) || []).length, 1)
  assert.equal((page.match(/devtoolsService\.updateProject\(/g) || []).length, 1)
  // A request's answer closes the dialog it belongs to, not whichever is open by then.
  assert.match(page, /setRemoving\(now => \(now === asked \? null : now\)\)/)
  assert.match(page, /setBusy\(now => \(now === asked \? null : now\)\)/)
})

test('the delete dialog asks one thing, with no server named', () => {
  const modal = read('../src/pages/ProjectsPage/DeleteProjectModal.tsx')
  assert.match(modal, /Are you sure you want to delete "\{name\}"\? This action cannot be undone\./)
  assert.doesNotMatch(modal, /varic\.ai|Varic server|webLocal/)
})

// ── the card ─────────────────────────────────────────────────────────────────────

test('a card offers Edit, Credentials, Delete to its owner, and nothing on a shared one', () => {
  assert.deepEqual(C.projectMenu(true), ['edit', 'credentials', 'delete'])
  assert.deepEqual(C.projectMenu(false), [])
})

test('Credentials is the project\'s own Integrations', () => {
  assert.equal(C.credentialsPath(41), '/devtools?project_id=41&tab=integrations&section=github')
  const src = read('../src/pages/ProjectsPage/ProjectCard.tsx')
  assert.match(src, /navigate\(credentialsPath\(project\.id\)\)/)
})

test('the card draws the menu the decision gave it, opens in place, and carries no plane tag', () => {
  const src = read('../src/pages/ProjectsPage/ProjectCard.tsx')
  assert.match(src, /const menu = projectMenu\(project\.is_owner !== false\)/)
  assert.match(src, /\{menu\.length > 0 && \(/)
  assert.match(src, /\{menu\.map\(action => \(/)
  assert.match(src, /const handleNavigate = \(\) => navigate\(openProjectUrl\(project\.id, search\)\)/)
  assert.doesNotMatch(src, /ExecutionModeBadge|execution_mode|onOpenCloud|Runs locally/)
})

test('the card\'s second line is the repository, else the folder with home as ~', () => {
  const src = read('../src/pages/ProjectsPage/ProjectCard.tsx')
  assert.match(src, /\{project\.github_repo \? \(/)
  assert.match(src, /\) : project\.folder && \(/)
  const m = src.match(/const homeAsTilde = \(path: string\) => (.+)\n/)
  const homeAsTilde = new Function('path', `return ${m[1]}`)
  assert.equal(homeAsTilde('/Users/ana/code/web'), '~/code/web')
  assert.equal(homeAsTilde('/home/ana'), '~')
  assert.equal(homeAsTilde('C:\\Users\\ana\\code'), '~\\code')
  assert.equal(homeAsTilde('/opt/code'), '/opt/code')
  assert.equal(homeAsTilde('/Users/ana2x/x'), '~/x')
})

test('a long folder path is cut in the middle: the folder\'s own name always shows', () => {
  const src = read('../src/pages/ProjectsPage/ProjectCard.tsx')
  const m = src.match(/const folderSplit = (\(path: string\) => .+)\n/)
  assert.ok(m, 'the card splits the path into a head that shrinks and a tail that does not')
  const folderSplit = new Function(`return ${m[1].replaceAll(': string', '')}`)()
  assert.deepEqual(folderSplit('~/code/clients/acme/web'), ['~/code/clients/acme', '/web'])
  assert.deepEqual(folderSplit('C:\\work\\web'), ['C:\\work', '\\web'])
  assert.deepEqual(folderSplit('web'), ['', 'web'])
  assert.match(src, /<Text as="span" truncate flexShrink=\{1\}>\{head\}<\/Text>/)
  assert.match(src, /<Text as="span" flexShrink=\{0\} whiteSpace="nowrap">\{tail\}<\/Text>/)
})

// ── the hosted swap ──────────────────────────────────────────────────────────────

test('openCloud passes the path, and a swap that did not happen is one sentence', async () => {
  const seen = []
  assert.equal(await C.openCloud(async (p) => { seen.push(p); return { ok: true } }, '/login'), '')
  assert.deepEqual(seen, ['/login'])
  assert.equal(await C.openCloud(async () => ({ ok: false, error: 'The server address must be https.' }), '/login'), 'The server address must be https.')
  assert.match(await C.openCloud(async () => ({ ok: false }), '/login'), /could not be opened/)
  assert.match(await C.openCloud(async () => { throw new Error('ipc') }, '/login'), /could not be opened/)
})

test('the hosted path carries the local theme and palette as vt / vp', () => {
  assert.equal(C.withLook('/devtools?project_id=41', { theme: 'light', palette: 'classic' }), '/devtools?project_id=41&vt=light&vp=classic')
  assert.equal(C.withLook('/login', { theme: 'dark' }), '/login?vt=dark')
  assert.equal(C.withLook('/devtools?project_id=4#tab', { theme: 'dark', palette: null }), '/devtools?project_id=4&vt=dark#tab')
  assert.equal(C.withLook('/devtools', {}), '/devtools')
})

test('the look is read off <html>: the dark class, and the palette the shell stamped', () => {
  const root = (dark, palette) => ({ classList: { contains: (c) => dark && c === 'dark' }, getAttribute: () => palette })
  assert.deepEqual(C.currentLook(root(true, 'iris')), { theme: 'dark', palette: 'iris' })
  assert.deepEqual(C.currentLook(root(false, null)), { theme: 'light', palette: null })
})

// ── agents on delete ─────────────────────────────────────────────────────────────

test('a project with agents: the server\'s 409 names them; any other failure is not an ask', () => {
  const ask = { response: { status: 409, data: { detail: '"Textkit" has agents: Bot, Ana.', agents: [{ id: 1, name: 'Bot' }, { id: 2, name: 'Ana' }] } } }
  assert.deepEqual(C.agentsAsked(ask), { sentence: '"Textkit" has agents: Bot, Ana.', agents: ['Bot', 'Ana'] })
  assert.equal(C.agentsAsked({ response: { status: 409, data: { detail: 'x' } } }), null)
  assert.equal(C.agentsAsked({ response: { status: 500 } }), null)
  assert.equal(C.agentsAsked(new Error('offline')), null)
})

test('delete asks about agents in its ONE dialog: the list already names them', () => {
  assert.deepEqual(C.agentsUpFront({ name: 'Textkit', agents: ['Bot', 'Ana'] }), {
    sentence: '"Textkit" has agents. Delete them with it, or keep them in the workspace without a project.',
    agents: ['Bot', 'Ana'],
  })
  assert.equal(C.agentsUpFront({ name: 'Textkit', agents: [] }), null)
  assert.equal(C.agentsUpFront({ name: 'Textkit' }), null, 'an older server: plain confirm, its 409 still asks')
  const page = read('../src/pages/ProjectsPage.tsx')
  assert.match(page, /onDelete=\{\(\) => \{ setAgentsAsk\(agentsUpFront\(project\)\); setRemoving\(project\) \}\}/)
})

test('the list names each project\'s agents on its card (R576)', () => {
  assert.equal(C.agentsLine({ card_agents: ['Bot', 'Ana'] }), 'Agents: Bot, Ana')
  assert.equal(C.agentsLine({ card_agents: [] }), '', 'only the app\'s own General: no line')
  assert.equal(C.agentsLine({ agents: ['General'], card_agents: [] }), '', 'the delete question still has it; the card does not')
  assert.equal(C.agentsLine({}), '', 'an older server lists none: the card says nothing')
  const src = read('../src/pages/ProjectsPage/ProjectCard.tsx')
  assert.match(src, /const agents = agentsLine\(project\)/)
  assert.match(src, /\{agents && \(/)
})
