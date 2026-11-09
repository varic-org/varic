// Cloud projects in the desktop app's ONE list (utils/cloudProjects.ts): what the shell
// answered → the list state, the merge with local projects (never one id space), the hosted
// paths the page asks the shell to open, and the `?new=1` ask on the hosted side.
//
// The leaf is import-free and is EXECUTED here. The wiring claims at the end are source
// assertions — this app has no component test runner.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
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

const row = (id, name, mode = 'cloud') => ({ id, name, execution_mode: mode })

// ── the list states ──────────────────────────────────────────────────────────────

test('signed in: the server\'s rows are the cloud projects', () => {
  const rows = [row(1, 'storefront'), row(9, 'billing')]
  assert.deepEqual(C.cloudListState({ signedIn: true, projects: rows }), { kind: 'ready', projects: rows })
  assert.deepEqual(C.cloudListState({ signedIn: true, projects: [] }), { kind: 'ready', projects: [] })
})

test('not signed in to the server draws nothing: the shell\'s sign-in page is on its way over this one', () => {
  assert.deepEqual(C.cloudListState({ signedIn: false, projects: [] }), { kind: 'loading' })
  assert.equal('CLOUD_SIGN_IN_LINE' in C, false)
  assert.equal('CLOUD_LOGIN_PATH' in C, false, 'the page cannot ask for the sign-in page: it is never open signed out')
  assert.doesNotMatch(read('../src/utils/cloudProjects.ts'), /kind: 'signed_out'/)
})

test('unreachable: the shell\'s sentence, whatever else the answer says', () => {
  const said = 'Your Varic server could not be reached.'
  assert.deepEqual(C.cloudListState({ signedIn: true, projects: [row(1, 'x')], error: said }), { kind: 'unreachable', text: said })
  assert.deepEqual(C.cloudListState({ signedIn: false, projects: [], error: said }), { kind: 'unreachable', text: said })
  // A read that threw has no sentence of its own; silence is not an option.
  assert.match(C.cloudListState(null).text, /could not be loaded/)
})

// ── one list, two id spaces ──────────────────────────────────────────────────────

test('local first, then cloud, each in its server\'s order', () => {
  const cards = C.mergeProjectCards([row(2, 'b', 'local'), row(1, 'a', 'local')],
    { kind: 'ready', projects: [row(7, 'z'), row(3, 'y')] })
  assert.deepEqual(cards.map(c => c.key), ['local:2', 'local:1', 'cloud:7', 'cloud:3'])
  assert.deepEqual(cards.map(c => c.cloud), [false, false, true, true])
})

test('a cloud project whose id equals a local id is a second card, not the same one', () => {
  const cards = C.mergeProjectCards([row(1, 'Textkit', 'local')], { kind: 'ready', projects: [row(1, 'storefront')] })
  assert.deepEqual(cards.map(c => [c.key, c.project.name]), [['local:1', 'Textkit'], ['cloud:1', 'storefront']])
  assert.equal(new Set(cards.map(c => c.key)).size, cards.length)
})

test('every hosted row is tagged Cloud, and a hosted row of a desktop project is left out', () => {
  // It opens nowhere from this app: the hosted side only says "runs on the desktop app".
  const cards = C.mergeProjectCards([row(1, 'a', 'local')],
    { kind: 'ready', projects: [row(5, 'elsewhere', 'local'), row(6, 'shop')] })
  assert.deepEqual(cards.map(c => [c.project.name, c.project.execution_mode]), [['a', 'local'], ['shop', 'cloud']])
})

test('local projects are listed in every cloud state', () => {
  const local = [row(1, 'a', 'local')]
  for (const cloud of [{ kind: 'none' }, { kind: 'loading' }, { kind: 'unreachable', text: 'x' }]) {
    assert.deepEqual(C.mergeProjectCards(local, cloud).map(c => c.key), ['local:1'], cloud.kind)
  }
})

// ── the hosted paths the shell is asked to open ──────────────────────────────────

test('the two hosted paths', () => {
  assert.equal(C.cloudProjectPath(41), '/devtools?project_id=41')
  assert.equal(C.CLOUD_NEW_PATH, '/devtools/projects?new=1')
})

test('openCloud passes the path, and a swap that did not happen is one sentence', async () => {
  const seen = []
  assert.equal(await C.openCloud(async (p) => { seen.push(p); return { ok: true } }, '/login'), '')
  assert.deepEqual(seen, ['/login'])
  assert.equal(await C.openCloud(async () => ({ ok: false, error: 'The server address must be https.' }), '/login'), 'The server address must be https.')
  assert.match(await C.openCloud(async () => ({ ok: false }), '/login'), /could not be opened/)
  assert.match(await C.openCloud(async () => { throw new Error('ipc') }, '/login'), /could not be opened/)
})

// ── `?new=1` on the hosted projects route ────────────────────────────────────────

test('?new=1 opens the wizard inside the desktop app\'s window, and nowhere else', () => {
  assert.equal(C.isCloudCreateAsk('?new=1', true), true)
  assert.equal(C.isCloudCreateAsk('?tab=workflows&new=1', true), true)
  assert.equal(C.isCloudCreateAsk('?new=1', false), false, 'a normal browser and a web-operator build are unchanged')
  for (const other of ['', '?new=0', '?new=true', '?new']) assert.equal(C.isCloudCreateAsk(other, true), false, other)
})

test('the hosted sign-in keeps ?new=1 for after it', async () => {
  const f = join(dirname(file), 'signupHref.mjs')
  writeFileSync(f, transformSync(read('../src/utils/signupHref.ts'), { loader: 'ts', format: 'esm' }).code)
  const { safeNext } = await import(f)
  const O = 'https://app.example'
  assert.equal(safeNext(encodeURIComponent(C.CLOUD_NEW_PATH), O), C.CLOUD_NEW_PATH)
  // …and RequireCloudSession sends it: only the bare projects route is left off `next`.
  const gate = read('../src/auth/RequireCloudSession.tsx')
  assert.match(gate, /const path = location\.pathname \+ location\.search/)
  assert.match(gate, /if \(path !== LOGIN_FALLBACK\) params\.push\(`next=\$\{encodeURIComponent\(path\)\}`\)/)
})

// ── wiring ───────────────────────────────────────────────────────────────────────

test('the projects page draws one list and has no second door', () => {
  const page = read('../src/pages/ProjectsPage.tsx')
  assert.match(page, /const cards = mergeProjectCards\(projects, cloud\)/)
  assert.match(page, /key=\{card\.key\}/)
  assert.match(page, /onOpenCloud=\{card\.cloud \? showCloud : undefined\}/)
  assert.match(page, /<CloudListRow cloud=\{cloud\} onRetry=\{reloadCloud\} \/>/)
  assert.doesNotMatch(page, /onSignIn|CLOUD_LOGIN_PATH/)
  assert.match(page, /onCloud=\{window\.varic\?\.openCloud \? \(\) => toCloud\(CLOUD_NEW_PATH\) : undefined\}/)
  // Every swap carries the look this page is in.
  assert.match(page, /openCloud\(open, withLook\(path, currentLook\(document\.documentElement\)\)\)/)
  assert.doesNotMatch(page, /CloudProjectsButton|openCloudWindow/)
  // Leaving the hosted wizard goes to the projects route — where the shell swaps back.
  assert.match(page, /if \(cloudCreate\) navigate\('\/devtools\/projects', \{ replace: true \}\)/)
})

// ── a cloud card does everything a local one does, where the project lives ───────

const card = (over) => C.projectMenu({ cloud: false, owner: true, webLocal: false, canWrite: true, ...over })

test('a cloud card offers Open, then what a local card offers, in the same order', () => {
  assert.deepEqual(card({}), ['edit', 'credentials', 'delete'])
  assert.deepEqual(card({ cloud: true }), ['open', 'edit', 'credentials', 'delete'])
})

test('a shared project keeps what it had: Open on a cloud card, no menu on a local one', () => {
  assert.deepEqual(card({ cloud: true, owner: false }), ['open'])
  assert.deepEqual(card({ owner: false }), [])
  assert.deepEqual(card({ owner: false, webLocal: true }), [])
})

test('a local project seen from the web is still Delete alone', () => {
  assert.deepEqual(card({ webLocal: true }), ['delete'])
})

test('a shell that cannot change a cloud project offers no Edit or Delete for one', () => {
  // The page updates without the shell: an older shell has no write channel.
  assert.deepEqual(card({ cloud: true, canWrite: false }), ['open', 'credentials'])
  assert.deepEqual(card({ canWrite: false }), ['edit', 'credentials', 'delete'], 'a local card never asks the shell')
})

test('Credentials on a cloud card is the hosted project\'s own Integrations, as it is for a local one', () => {
  assert.equal(C.cloudCredentialsPath(41), '/devtools?project_id=41&tab=integrations&section=github')
  const src = read('../src/pages/ProjectsPage/ProjectCard.tsx')
  assert.match(src, /if \(onOpenCloud\) onOpenCloud\(cloudCredentialsPath\(project\.id\)\)\n\s+else navigate\(`\/devtools\?project_id=\$\{project\.id\}&tab=integrations&section=github`\)/)
})

test('Rename and Delete are asked of the shell by action and id: the page names no path', async () => {
  const asked = []
  const shell = (answer) => async (change) => { asked.push(change); return answer }
  assert.equal(await C.writeCloud(shell({ ok: true }), { action: 'delete', id: 7 }), '')
  assert.equal(await C.writeCloud(shell({ ok: true }), { action: 'rename', id: 7, name: 'Storefront' }), '')
  assert.deepEqual(asked, [{ action: 'delete', id: 7 }, { action: 'rename', id: 7, name: 'Storefront' }])
})

test('a change that did not happen is the server\'s sentence, or one of the page\'s own', async () => {
  const said = 'Project not found'
  assert.equal(await C.writeCloud(async () => ({ ok: false, error: said }), { action: 'delete', id: 7 }), said)
  assert.equal(await C.writeCloud(async () => ({ ok: false, error: 'Your Varic server could not be reached.' }), { action: 'delete', id: 7 }),
    'Your Varic server could not be reached.')
  assert.match(await C.writeCloud(async () => ({ ok: false }), { action: 'delete', id: 7 }), /could not be changed/)
  assert.match(await C.writeCloud(async () => { throw new Error('ipc') }, { action: 'delete', id: 7 }), /could not be changed/)
  assert.match(await C.writeCloud(undefined, { action: 'delete', id: 7 }), /could not be changed/)
})

test('the card draws the menu the decision gave it, and a cloud card opens on the hosted side', () => {
  const src = read('../src/pages/ProjectsPage/ProjectCard.tsx')
  assert.match(src, /const menu = projectMenu\(\{ cloud: !!onOpenCloud, owner: project\.is_owner !== false, webLocal, canWrite: !!onEdit \}\)/)
  assert.match(src, /\{menu\.length > 0 && \(/)
  assert.match(src, /\{menu\.map\(action => \(/)
  assert.match(src, /if \(onOpenCloud\) onOpenCloud\(cloudProjectPath\(project\.id\)\)\n\s+else navigate\(openProjectUrl\(project\.id, search\)\)/)
})

// ── two id spaces: a card's change goes to the server its project lives on ───────
//
// Local ids and hosted ids both count from 1, so "project 3" is two projects. These run the
// routing the page runs (`removeProject`, `renameProject`, `editValues`, `deleteKind`) with a
// LOCAL card and a CLOUD card that share id 3, and count what reaches each backend.

function twoBackends({ localSays = '', cloudSays = { ok: true } } = {}) {
  const calls = []
  const doors = {
    local: {
      remove: async (id, agents) => { calls.push(['local.remove', id, ...(agents ? [agents] : [])]); return { sentence: localSays, agents: null } },
      rename: async (id, name, repo) => { calls.push(['local.rename', id, name, repo]); return localSays },
      reload: () => calls.push(['local.reload']),
    },
    cloud: {
      write: async (change) => { calls.push(['cloud.write', change]); return cloudSays },
      reload: () => calls.push(['cloud.reload']),
    },
  }
  return { calls, doors }
}
const [localCard, cloudCard] = C.mergeProjectCards(
  [{ id: 3, name: 'Textkit', execution_mode: 'local', github_repo: 'acme/textkit' }],
  { kind: 'ready', projects: [{ id: 3, name: 'Storefront', execution_mode: 'cloud', github_repo: 'acme/storefront' }] })

test('the two cards share an id and nothing else', () => {
  assert.deepEqual([localCard.key, cloudCard.key], ['local:3', 'cloud:3'])
  assert.equal(localCard.project.id, cloudCard.project.id)
})

test('Delete on the cloud card reaches the hosted server only; on the local card, the local backend only', async () => {
  const done = { sentence: '', agents: null }
  const hosted = twoBackends()
  assert.deepEqual(await C.removeProject(cloudCard, hosted.doors), done)
  assert.deepEqual(hosted.calls, [['cloud.write', { action: 'delete', id: 3 }], ['cloud.reload']])
  const local = twoBackends()
  assert.deepEqual(await C.removeProject(localCard, local.doors), done)
  assert.deepEqual(local.calls, [['local.remove', 3], ['local.reload']])
})

test('Edit on the cloud card renames on the hosted server and makes no local-backend call', async () => {
  const hosted = twoBackends()
  assert.equal(await C.renameProject(cloudCard, 'Shopfront', 'acme/other', hosted.doors), '')
  assert.deepEqual(hosted.calls, [['cloud.write', { action: 'rename', id: 3, name: 'Shopfront' }], ['cloud.reload']])
  assert.equal(hosted.calls.some(([door]) => door.startsWith('local.')), false)
  const local = twoBackends()
  assert.equal(await C.renameProject(localCard, 'Textkit 2', 'acme/textkit', local.doors), '')
  assert.deepEqual(local.calls, [['local.rename', 3, 'Textkit 2', 'acme/textkit'], ['local.reload']])
})

test('the Edit panel is told which server the project is on: a cloud one is the name alone', () => {
  assert.deepEqual(C.editValues(cloudCard), { id: 3, name: 'Storefront', github_repo: '', hosted: true })
  assert.deepEqual(C.editValues(localCard), { id: 3, name: 'Textkit', github_repo: 'acme/textkit', hosted: false })
})

test('the Delete dialog is told which server too', () => {
  assert.equal(C.deleteKind(cloudCard, false), 'cloud')
  assert.equal(C.deleteKind(localCard, false), 'local')
  assert.equal(C.deleteKind(localCard, true), 'webLocal')
  // A hosted row is never "a local project seen from the web", whatever the host says.
  assert.equal(C.deleteKind(cloudCard, true), 'cloud')
})

test('a cloud change that was refused, or timed out, still reads the hosted list again', async () => {
  // A DELETE that reached the server and timed out here was made: the card must not stay.
  for (const change of [async (d) => (await C.removeProject(cloudCard, d)).sentence, (d) => C.renameProject(cloudCard, 'x', '', d)]) {
    const { calls, doors } = twoBackends({ cloudSays: { ok: false, error: 'Your Varic server could not be reached.' } })
    assert.equal(await change(doors), 'Your Varic server could not be reached.')
    assert.deepEqual(calls.map(([door]) => door), ['cloud.write', 'cloud.reload'])
  }
  // A shell with no way to make the change still answers, and still asks nothing local.
  const { calls, doors } = twoBackends()
  doors.cloud.write = undefined
  assert.match((await C.removeProject(cloudCard, doors)).sentence, /could not be changed/)
  assert.deepEqual(calls, [['cloud.reload']])
})

test('a project with agents: the server asks, the dialog keeps the card, and the choice goes to its server', async () => {
  const hosted = twoBackends({ cloudSays: { ok: false, error: '"Storefront" has agents: Bot.', agents: true } })
  assert.deepEqual(await C.removeProject(cloudCard, hosted.doors), { sentence: '"Storefront" has agents: Bot.', agents: [] })
  const kept = twoBackends()
  await C.removeProject(cloudCard, kept.doors, 'detach')
  assert.deepEqual(kept.calls[0], ['cloud.write', { action: 'delete', id: 3, agents: 'detach' }])
  const local = twoBackends()
  await C.removeProject(localCard, local.doors, 'delete')
  assert.deepEqual(local.calls, [['local.remove', 3, 'delete'], ['local.reload']])
  // The local server's 409 names them; any other failure is not an ask.
  const ask = { response: { status: 409, data: { detail: '"Textkit" has agents: Bot, Ana.', agents: [{ id: 1, name: 'Bot' }, { id: 2, name: 'Ana' }] } } }
  assert.deepEqual(C.agentsAsked(ask), { sentence: '"Textkit" has agents: Bot, Ana.', agents: ['Bot', 'Ana'] })
  assert.equal(C.agentsAsked({ response: { status: 409, data: { detail: 'x' } } }), null)
  assert.equal(C.agentsAsked({ response: { status: 500 } }), null)
  assert.equal(C.agentsAsked(new Error('offline')), null)
})

test('a local change that failed says so and leaves both lists as they were', async () => {
  const { calls, doors } = twoBackends({ localSays: 'Failed to delete project' })
  assert.deepEqual(await C.removeProject(localCard, doors), { sentence: 'Failed to delete project', agents: null })
  assert.deepEqual(calls, [['local.remove', 3]])
})

test('the page hands each card to that routing as it was merged, and asks only a shell that can', () => {
  const page = read('../src/pages/ProjectsPage.tsx')
  // Nothing to execute here: these are the three places the page passes a card on.
  assert.match(page, /onEdit=\{card\.cloud && !cloudWrite \? undefined : \(\) => openEdit\(card\)\}/)
  assert.match(page, /onDelete=\{\(\) => \{ setAgentsAsk\(agentsUpFront\(card\.project\)\); setRemoving\(\{ card, kind: deleteKind\(card, webLocal\(card\.project\)\) \}\) \}\}/)
  assert.match(page, /removeProject\(asked\.card, doors, agents\)/)
  assert.match(page, /renameProject\(editing, name, githubRepo, doors\)/)
  assert.match(page, /useMemo\(\(\) => \(editing \? editValues\(editing\) : undefined\), \[editing\]\)/)
  // The page's own backend is reached through the local door, and only there.
  assert.equal((page.match(/devtoolsService\.deleteProject\(/g) || []).length, 1)
  assert.equal((page.match(/devtoolsService\.updateProject\(/g) || []).length, 1)
  // A request's answer closes the dialog it belongs to, not whichever is open by then.
  assert.match(page, /setRemoving\(now => \(now === asked \? null : now\)\)/)
  assert.match(page, /setBusy\(now => \(now === asked \? null : now\)\)/)
})

test('the cloud Edit panel is the name alone, and asks the local backend nothing about GitHub', () => {
  const state = read('../src/pages/ProjectsPage/ProjectModal/state.tsx')
  assert.match(state, /const githubEnabled = isOpen && isCloudFlow && !initialValues\?\.hosted/)
  const index = read('../src/pages/ProjectsPage/ProjectModal/index.tsx')
  assert.match(index, /\{!initialValues\?\.hosted && editRepoField\}/)
})

test('deleting a cloud project says what the server does, and that this computer is untouched', () => {
  const modal = read('../src/pages/ProjectsPage/DeleteProjectModal.tsx')
  assert.match(modal, /from your Varic server for everyone it is shared with/)
  assert.match(modal, /Nothing on this computer is\s+touched/)
  // The local and web-local dialogs keep their words.
  assert.match(modal, /Are you sure you want to delete "\{name\}"\? This action cannot be undone\./)
  assert.match(modal, /This removes "\{name\}" from varic\.ai/)
})

test('a first read draws nothing, and a re-read keeps what is on screen', () => {
  const hook = read('../src/pages/ProjectsPage/useCloudProjects.ts')
  assert.equal((hook.match(/kind: 'loading'/g) || []).length, 1, 'loading is the initial state only')
  assert.match(hook, /return bridge\?\.onCloudChanged\?\.\(reload\)/)
})

test('the one row under the list is "could not reach the server / Retry"; there is no sign-in row', () => {
  const row = read('../src/pages/ProjectsPage/CloudListRow.tsx')
  assert.match(row, /if \(cloud\.kind !== 'unreachable'\) return null/)
  assert.match(row, /<Button variant="outline" size="sm" onClick=\{onRetry\}>Retry<\/Button>/)
  assert.doesNotMatch(row, /[Ss]ign in|signed_out|onSignIn/)
})

// ── the look rides every hosted path the page asks for ───────────────────────────

test('the hosted path carries the local theme and palette as vt / vp', () => {
  assert.equal(C.withLook('/devtools/projects?new=1', { theme: 'dark', palette: 'iris' }), '/devtools/projects?new=1&vt=dark&vp=iris')
  assert.equal(C.withLook(C.cloudProjectPath(41), { theme: 'light', palette: 'classic' }), '/devtools?project_id=41&vt=light&vp=classic')
  assert.equal(C.withLook('/login', { theme: 'dark' }), '/login?vt=dark')
  assert.equal(C.withLook('/devtools?project_id=4#tab', { theme: 'dark', palette: null }), '/devtools?project_id=4&vt=dark#tab')
  // Nothing known about the look: the path is the path.
  assert.equal(C.withLook('/devtools/projects?new=1', {}), '/devtools/projects?new=1')
})

test('the look is read off <html>: the dark class, and the palette the shell stamped', () => {
  const root = (dark, palette) => ({ classList: { contains: (c) => dark && c === 'dark' }, getAttribute: () => palette })
  assert.deepEqual(C.currentLook(root(true, 'iris')), { theme: 'dark', palette: 'iris' })
  // A browser on the app's backend has no palette attribute: only the theme is sent.
  assert.deepEqual(C.currentLook(root(false, null)), { theme: 'light', palette: null })
})

test('Cloud → Next keeps the local wizard up and busy until the hosted one is on screen', () => {
  const index = read('../src/pages/ProjectsPage/ProjectModal/index.tsx')
  assert.match(index, /disabled=\{!canAdvance \|\| submitting\} loading=\{submitting\}/)
  const state = read('../src/pages/ProjectsPage/ProjectModal/state.tsx')
  // Closed only once the swap answered; a refusal stays in the wizard as its banner.
  assert.match(state, /setSubmitting\(true\); setSubmitError\(null\)\s*onCloud\(\)\s*\.then\(sentence => \{ if \(sentence\) setSubmitError\(sentence\); else onClose\(\) \}\)/)
})

test('delete asks about agents in its ONE dialog: the list already names them', () => {
  assert.deepEqual(C.agentsUpFront({ name: 'Textkit', agents: ['Bot', 'Ana'] }), {
    sentence: '"Textkit" has agents. Delete them with it, or keep them in the workspace without a project.',
    agents: ['Bot', 'Ana'],
  })
  assert.equal(C.agentsUpFront({ name: 'Textkit', agents: [] }), null)
  assert.equal(C.agentsUpFront({ name: 'Textkit' }), null, 'an older server: plain confirm, its 409 still asks')
})

test('the card opens the delete dialog with its agents already asked about', () => {
  const page = read('../src/pages/ProjectsPage.tsx')
  assert.match(page, /onDelete=\{\(\) => \{ setAgentsAsk\(agentsUpFront\(card\.project\)\)/)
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
