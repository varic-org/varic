// Teams & account → Account carries a "Password" card for accounts that have one: collapsed to a
// button, it opens three labelled password fields and posts to the session-authed endpoint.
//
// Run: npm test -w apps/frontend
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const src = (rel) => readFileSync(join(here, '../src', rel), 'utf8')
const card = src('pages/DevToolsPage/TeamTab/PasswordCard.tsx')

test('the card mounts between Sign-in and Workspaces, only for accounts with a password', () => {
  const pane = src('pages/DevToolsPage/TeamTab/AccountPane.tsx')
  const signIn = pane.indexOf('<SettingsCard title="Sign-in">')
  const password = pane.indexOf('{me?.has_usable_password && <PasswordCard />}')
  const workspaces = pane.indexOf('<SettingsCard title={`Workspaces')
  assert.ok(signIn > -1 && password > signIn && workspaces > password)
  assert.match(src('services/devtoolsService/projectTypes.ts'), /has_usable_password\?: boolean/)
})

test('it posts both passwords to the change-password route', () => {
  assert.match(src('services/devtoolsService/authApi.ts'),
    /changePassword: \(currentPassword: string, newPassword: string\): Promise<void> =>\s*api\.post\('\/api\/devtools\/change-password\/', \{ current_password: currentPassword, new_password: newPassword \}\)/)
  assert.match(card, /devtoolsService\.changePassword\(current, next\)/)
})

test('collapsed: a caption and an outline button that says whether it is open', () => {
  assert.match(card, /Used to sign in on other devices and in the browser\./)
  assert.match(card, /<Button ref=\{toggle\} variant="outline" size="sm" aria-expanded=\{open\}/)
})

test('open: three labelled password fields with the right autocomplete', () => {
  assert.match(card, /<Field label="Current password">\s*<Input type="password" autoComplete="current-password" autoFocus/)
  assert.match(card, /<Field label="New password" helperText="At least 10 characters\. Not only numbers, and not close to your email\.">\s*<Input type="password" autoComplete="new-password"/)
  assert.match(card, /<Field\s+label="Confirm new password"\s+invalid=\{mismatch\}\s+errorText="Doesn't match the new password\."/)
  assert.equal(card.match(/disabled=\{saving\}/g).length, 3)
  assert.match(card, /role="group" aria-label="Change password"/)
})

test('submit needs all three, a matching confirm and no save in flight; no client strength check', () => {
  assert.match(card, /const canSubmit = !!current && !!next && next === confirm && !saving/)
  assert.match(card, /const mismatch = !!confirm && confirm !== next/)
  assert.match(card, /if \(e\.key === 'Enter' && canSubmit\) submit\(\)/)
  assert.match(card, /<Button variant="solid" size="sm" loading=\{saving\} disabled=\{!canSubmit\} onClick=\{submit\}>\s*Update password/)
  assert.doesNotMatch(card, /<form|\.length < 10|minLength/)
})

test('a server error shows above the actions and keeps the fields; success collapses with a live note', () => {
  assert.match(card, /<Text role="alert" textStyle="bodySmall" color="danger\.solid" mt="12px">/)
  assert.match(card, /\.catch\(err => setError\(extractError\(err\)\)\)/)
  assert.match(card, /aria-live="polite"/)
  assert.match(card, /Password changed\. Other browser and desktop sessions were signed out; this one stays signed in\./)
  assert.match(card, /toggle\.current\?\.focus\(\)/)
})
