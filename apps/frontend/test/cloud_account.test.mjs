// Sign in to Varic first, seen from the page (utils/cloudAccount.ts). In the desktop app the
// signed-in account is the Varic server's and the SHELL holds it: the page prints it (never
// the app's fixed local user), and Log out is the shell's.
//
// The leaf is import-free and is EXECUTED here. The wiring claims are source assertions —
// this app has no component test runner.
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
const file = join(mkdtempSync(join(tmpdir(), 'cloud-account-test-')), 'cloudAccount.mjs')
writeFileSync(file, transformSync(read('../src/utils/cloudAccount.ts'), { loader: 'ts', format: 'esm' }).code)
const A = await import(file)

const ada = { email: 'ada@example.com', name: '', workspace: 'Analytical Engines' }
const LOCAL_USER = 'local@varic.invalid'

// ── who is printed ───────────────────────────────────────────────────────────────

test('in the desktop app the address is the hosted account\'s, and never the local user\'s', () => {
  assert.equal(A.shownEmail(true, ada, LOCAL_USER), 'ada@example.com')
  assert.equal(A.shownEmail(true, null, LOCAL_USER), '', 'the server could not be asked: nothing, not a placeholder')
})

test('everywhere else the address is the session\'s own', () => {
  assert.equal(A.shownEmail(false, null, 'grace@example.com'), 'grace@example.com')
  assert.equal(A.shownEmail(false, ada, 'grace@example.com'), 'grace@example.com')
})

test('the workspace is the hosted account\'s when the shell named one', () => {
  assert.equal(A.shownWorkspace(ada, 'Personal'), 'Analytical Engines')
  assert.equal(A.shownWorkspace(null, 'Personal'), 'Personal')
  assert.equal(A.shownWorkspace({ ...ada, workspace: '' }, 'Personal'), 'Personal')
})

// ── Log out ──────────────────────────────────────────────────────────────────────

test('Log out: the shell\'s in the desktop app, the server\'s on the web, absent with neither', () => {
  assert.equal(A.logoutLane({ shell: true, fixedUser: true }), 'shell')
  assert.equal(A.logoutLane({ shell: true, fixedUser: false }), 'shell')
  assert.equal(A.logoutLane({ shell: false, fixedUser: false }), 'web')
  assert.equal(A.logoutLane({ shell: false, fixedUser: true }), null, 'a plain browser on the app\'s backend')
})

test('the nav shows Log out wherever there is a lane, and in the app it is the shell that signs out', () => {
  const nav = read('../src/design-system/components/Nav.tsx')
  assert.match(nav, /const lane = logoutLane\(\{ shell: !!window\.varic\?\.cloudSignOut, fixedUser: isFixedUserHost\(\) \}\)/)
  assert.match(nav, /const handleLogout = \(\) => \{\n\s+if \(lane === 'shell'\) return void window\.varic\?\.cloudSignOut\(\)/)
  assert.match(nav, /\{lane && \(\s+<Tooltip label="Log out">/)
  assert.doesNotMatch(nav, /\{!isFixedUserHost\(\) && \(\s+<Tooltip label="Log out">/)
})

test('signing out inside the desktop app\'s cloud view goes to the sign-in page, which the shell reads as the gate', () => {
  assert.match(read('../src/design-system/components/Nav.tsx'),
    /if \(isCloudWindowHost\(\)\) \{\s+clearCloudSessionBreadcrumb\(\)[^\n]*\n\s+window\.location\.assign\('\/login'\)\s+return/)
})

test('the hosted sign-in page has no way back to the app: there is nothing behind it', () => {
  const login = read('../src/pages/LoginPage.tsx')
  assert.doesNotMatch(login, /Back to projects|isCloudWindowHost/)
  // Sign-in still continues to where it was headed.
  assert.match(login, /navigate\(safeNext\(searchParams\.get\('next'\), window\.location\.origin\), \{ replace: true \}\)/)
})

// ── the account, where the app prints one ────────────────────────────────────────

test('the account is read from the shell, re-read when it changes, and absent off the desktop', () => {
  const hook = read('../src/auth/useCloudAccount.ts')
  assert.match(hook, /if \(!bridge\?\.cloudAccount\) return/)
  assert.match(hook, /const off = bridge\.onCloudChanged\?\.\(read\)/)
  assert.match(hook, /useState<CloudAccount \| null>\(null\)/)
})

test('the workspace switcher\'s button names the row it checks, and prints the hosted address', () => {
  const src = read('../src/design-system/components/WorkspaceSwitcher.tsx')
  assert.match(src, /const signedInAs = shownEmail\(hasCloudAccount\(\), account, email\)/)
  assert.match(src, /\{currentRow\?\.name \?\? 'No workspace'\}/)
  assert.doesNotMatch(src, /shownWorkspace\(/)
  assert.match(src, /Signed in as \{signedInAs\}/)
  assert.doesNotMatch(src, /Signed in as \{email\}/)
})

test('settings prints the hosted address in the rail and on the Account pane', () => {
  const page = read('../src/pages/DevToolsPage/TeamTab/index.tsx')
  assert.match(page, /const email = shownEmail\(hasCloudAccount\(\), useCloudAccount\(\), me\?\.email \?\? ''\)/)
  assert.match(page, /railRow\('account', 'Account', email \|\| undefined\)/)
  assert.match(page, /<AccountPane me=\{me\} email=\{email\} workspaces=\{workspaces\} \/>/)
  const pane = read('../src/pages/DevToolsPage/TeamTab/AccountPane.tsx')
  assert.match(pane, /<InfoRow label="Email" value=\{email \|\| '—'\} mono divider=\{false\} \/>/)
  assert.doesNotMatch(pane, /me\?\.email/)
})

test('the bridge types say what crosses: three strings and the joined workspaces\' names, and a sign-out that takes nothing', () => {
  const env = read('../src/vite-env.d.ts')
  assert.match(env, /cloudAccount: \(\) => Promise<import\('\.\/utils\/cloudAccount'\)\.CloudAccount \| null>/)
  assert.match(env, /cloudSignOut: \(\) => Promise<\{ ok: boolean; error\?: string \}>/)
  assert.match(read('../src/utils/cloudAccount.ts'), /export interface CloudAccount \{\n  email: string\n  name: string\n  workspace: string\n[^}]*workspaces\?: CloudWorkspace\[\]\n\}/)
  assert.match(read('../src/utils/cloudAccount.ts'), /export interface CloudWorkspace \{ id: number; name: string; slug: string; active\?: boolean \}/)
})

// ── the switcher: workspace names only, the same on every origin ─────────────────────

const joined = [{ id: 1, name: "local's workspace", slug: 'local', status: 'active', is_active: true }]
const cloud = [{ id: 7, name: 'Acme', slug: 'acme', active: false }, { id: 9, name: 'Side', slug: 'side', active: true }]

test('the desktop page lists the signed-in workspaces by name, the active one checked', () => {
  const rows = A.switcherRows(joined, 1, { shell: true, cloud })
  assert.deepEqual(rows.map(r => [r.key, r.id, r.name, r.current]), [['ws-7', 7, 'Acme', false], ['ws-9', 9, 'Side', true]])
  assert.deepEqual(A.switcherRows(joined, 1, { shell: true, cloud: undefined }), [])
})

test('the hosted page in the app and the web list their own workspaces, and nothing else', () => {
  const hosted = [{ id: 7, name: 'Acme', slug: 'acme', status: 'active', is_active: true }]
  assert.deepEqual(A.switcherRows(hosted, 7, { shell: false, cloud: undefined }).map(r => [r.key, r.name, r.current]), [['ws-7', 'Acme', true]])
  assert.deepEqual(A.switcherRows(joined, 1, { shell: false, cloud: undefined }).map(r => r.name), ["local's workspace"])
})

test('no "This computer", no Local or Cloud tag: a workspace is not local or cloud', () => {
  const src = read('../src/utils/cloudAccount.ts')
  for (const gone of ['LOCAL_LABEL', 'LOCAL_HOME_PATH', 'plane', 'This computer', 'cloudWorkspacePath', 'workspaceAsked']) {
    assert.ok(!src.includes(gone), gone)
  }
  for (const row of A.switcherRows(joined, 1, { shell: true, cloud })) assert.equal('plane' in row, false)
  const sw = read('../src/design-system/components/WorkspaceSwitcher.tsx')
  assert.doesNotMatch(sw, /'Cloud' : 'Local'|plane/)
})

test('in the app, choosing a workspace activates it on the Varic server through the shell', () => {
  const sw = read('../src/design-system/components/WorkspaceSwitcher.tsx')
  assert.match(sw, /writeCloud\(window\.varic\?\.cloudProjectWrite, \{ action: 'activate', id: row\.id \}\)/)
  assert.match(read('../src/utils/cloudProjects.ts'), /\{ action: 'activate'; id: number \}/)
})
