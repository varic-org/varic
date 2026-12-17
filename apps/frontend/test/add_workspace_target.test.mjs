// The header's Create/Join a workspace in the desktop app (utils/cloudAccount.ts). Signed in to a
// Varic server, the switcher lists that account's workspaces, so Create/Join must act on that
// server — its onboarding in the cloud view — and hand back to the app's Projects, never make a
// workspace on the app's own one-user backend.
//
// The leaf is EXECUTED; the wiring claims are source assertions (no component test runner).
//
// Run: node --test test/add_workspace_target.test.mjs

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
const dir = mkdtempSync(join(tmpdir(), 'add-workspace-target-'))
const load = async (rel, name) => {
  writeFileSync(join(dir, name), transformSync(read(rel), { loader: 'ts', format: 'esm' }).code)
  return import(join(dir, name))
}
const { addWorkspaceTarget } = await load('../src/utils/cloudAccount.ts', 'cloudAccount.mjs')
const { safeNext } = await load('../src/utils/signupHref.ts', 'signupHref.mjs')

test('a web page creates and joins on its own server', () => {
  for (const shell of [false, true]) {
    assert.deepEqual(addWorkspaceTarget('create', { shell, fixedUser: false }),
      { cloud: false, path: '/onboarding?mode=add&step=create' })
  }
  assert.deepEqual(addWorkspaceTarget('join', { shell: false, fixedUser: false }),
    { cloud: false, path: '/onboarding?mode=add&step=join' })
})

test('the app\'s one-user backend with no server account offers neither', () => {
  assert.equal(addWorkspaceTarget('create', { shell: false, fixedUser: true }), null)
  assert.equal(addWorkspaceTarget('join', { shell: false, fixedUser: true }), null)
})

test('the app signed in to a server opens that server\'s onboarding, handing back to Projects', () => {
  for (const step of ['create', 'join']) {
    const target = addWorkspaceTarget(step, { shell: true, fixedUser: true })
    assert.equal(target.cloud, true)
    const url = new URL(target.path, 'https://varic.example')
    assert.equal(url.pathname, '/onboarding')
    assert.equal(url.searchParams.get('mode'), 'add')
    assert.equal(url.searchParams.get('step'), step)
    // /devtools/projects is handed back to the app by the cloud view; plain /devtools is not.
    assert.equal(url.searchParams.get('next'), '/devtools/projects')
    assert.equal(safeNext(url.searchParams.get('next'), url.origin), '/devtools/projects')
  }
})

test('the switcher shows Create/Join exactly when there is a target, and shows the error back', () => {
  const src = read('../src/design-system/components/WorkspaceSwitcher.tsx')
  assert.match(src, /canAdd = addWorkspaceTarget\('create', \{ shell, fixedUser: isFixedUserHost\(\) \}\) !== null/)
  assert.match(src, /\{canAdd && \(/)
  assert.doesNotMatch(src, /\{!isFixedUserHost\(\) && \(/)
  assert.match(src, /onSelect=\{add\(onCreateWorkspace\)\}/)
  assert.match(src, /onSelect=\{add\(onJoinWorkspace\)\}/)
  assert.match(src, /if \(e\) setError\(e\)/)
})

test('the header routes a cloud target through openTeam and returns its sentence', () => {
  const src = read('../src/design-system/components/Nav.tsx')
  assert.match(src, /if \(target\?\.cloud\) return openTeam\(target\.path\)/)
  assert.match(src, /onCreateWorkspace=\{\(\) => addWorkspace\('create'\)\}/)
  assert.match(src, /onJoinWorkspace=\{\(\) => addWorkspace\('join'\)\}/)
})

test('Cancel leaves the way completion does: by the checked `next`', () => {
  const src = read('../src/pages/OnboardingRoute.tsx')
  assert.match(src, /const leave = \(\) => \{\s*(\/\/.*\s*)*navigate\(safeNext\(params\.get\('next'\), window\.location\.origin\)/)
  assert.match(src, /onComplete=\{leave\}/)
  assert.match(src, /onCancel=\{add \? leave : undefined\}/)
  assert.doesNotMatch(src, /navigate\('\/devtools'/)
})

test('a waiting join request still has a way out: "Done", by the same exit as Cancel', () => {
  const src = read('../src/pages/OnboardingPage/index.tsx')
  assert.doesNotMatch(src, /step !== 'pending' && \(/)
  assert.match(src, /mode === 'add' && onCancel && \(/)
  assert.match(src, /\{step === 'pending' \? 'Done' : 'Cancel'\}/)
})
