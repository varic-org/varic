// The header's workspace menu: where a new workspace is made, and where joining one goes.
// In the desktop app "New workspace…" opens /workspaces/new, which makes a local one on this
// computer's backend (many allowed) or hands a cloud one to the Varic server; "Join a team…" opens
// the server's own join step, once signed in there. The web keeps its server's own Create/Join.
// The page itself is test/new_workspace_page.test.mjs.
//
// Source assertions: this app has no component test runner.
//
// Run: node --test test/add_workspace_target.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const read = (rel) => readFileSync(join(here, rel), 'utf8')
const SWITCHER = read('../src/components/WorkspaceSwitcher/index.tsx')
const PAGE = read('../src/pages/NewWorkspacePage.tsx')

test('the desktop menu offers New workspace and Join a team; the web its server’s Create and Join', () => {
  assert.match(SWITCHER, /export const NEW_WORKSPACE_PATH = '\/workspaces\/new'/)
  const [desktop, web] = SWITCHER.slice(SWITCHER.indexOf('{desktop ? (')).split(') : (')
  assert.match(desktop, /value="new-workspace" onSelect=\{\(\) => goLocal\(over \? NEW_WORKSPACE_FROM_CLOUD_PATH : NEW_WORKSPACE_PATH\)\}>New workspace…/)
  assert.match(desktop, /\{signedIn && \(\s*<Menu\.Item value="join-team" onSelect=\{run\(\(\) => openTeamPage\('\/onboarding\?mode=add&step=join'\)\)\}>Join a team…/)
  assert.match(SWITCHER, /const signedIn = team\.list\?\.state === 'in'/)
  assert.match(web, /value="create-workspace" onSelect=\{run\(onCreateWorkspace\)\}>Create a workspace/)
  assert.match(web, /value="join-workspace" onSelect=\{run\(onJoinWorkspace\)\}>Join a workspace/)
})

test('the team page draws no menu of its own: the app draws this computer’s over it', () => {
  assert.match(SWITCHER, /\{place === 'teamPage' \? trigger : \(/)
  assert.doesNotMatch(SWITCHER, /Your workspaces on this computer/)
})

test('Cancel on New workspace, opened from a team page, goes back to that page', () => {
  assert.match(SWITCHER, /NEW_WORKSPACE_FROM_CLOUD_PATH = `\$\{NEW_WORKSPACE_PATH\}\?from=cloud`/)
  assert.match(PAGE, /if \(params\.get\('from'\) !== 'cloud'\) \{[^}]*\}[^}]*\}\s*void openTeam\('\/devtools'\)/)
})

test('the team choice reads the sign-in again when the team page comes and goes: never a stale "Continue to sign in"', () => {
  assert.match(PAGE, /const team = useTeamList\(\)\.list/)
  assert.doesNotMatch(PAGE, /function useTeam\(/)
})

test('signing out on the team page lands on this computer’s page, never the server’s sign-in', () => {
  const nav = read('../src/design-system/components/Nav.tsx')
  const logout = nav.slice(nav.indexOf('const handleLogout'), nav.indexOf('devtoolsService.logout()'))
  assert.match(logout, /if \(isCloudWindowHost\(\)\) \{[^}]*window\.location\.assign\('\/this-computer'\)/)
  assert.doesNotMatch(logout, /assign\('\/login'\)/)
})
