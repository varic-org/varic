// The login page's "Create an account" link must carry an invitation through (R443/R444 e2e,
// 2026-10-02): a signed-out invite link bounces to /login?next=/invite/<token>, and a plain
// /signup there dropped the token — so an invite-only server refused the invited teammate.
//
// Run: node --test test/signup_href.test.mjs

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'signup-href-'))
const src = readFileSync(join(here, '../src/utils/signupHref.ts'), 'utf8')
writeFileSync(join(outDir, 'signupHref.mjs'), transformSync(src, { loader: 'ts', format: 'esm' }).code)
const { createWorkspacePath, loginHref, nextParam, safeNext, signupHref, workspaceNameFrom } = await import(join(outDir, 'signupHref.mjs'))
const O = 'https://varic.example.com'

test('R443: an invite next becomes the signup invite_token, and is not sent back to the spent invite', () => {
  const href = signupHref('/invite/tok_AB-12', O)
  const u = new URL(href, O)
  assert.equal(u.pathname, '/signup')
  assert.equal(u.searchParams.get('invite_token'), 'tok_AB-12')
  assert.equal(u.searchParams.get('next'), null, 'signup redeems it; /invite/<token> would then say "no longer valid"')
})

test('R443: an encoded invite next is recognised too', () => {
  const u = new URL(signupHref(encodeURIComponent('/invite/xyz'), O), O)
  assert.equal(u.searchParams.get('invite_token'), 'xyz')
})

test('any other safe next is carried without a token; none gives plain /signup', () => {
  const u = new URL(signupHref('/settings', O), O)
  assert.equal(u.searchParams.get('invite_token'), null)
  assert.equal(u.searchParams.get('next'), '/settings')
  assert.equal(signupHref(null, O), '/signup')
})

test('a foreign next never leaks into the signup link', () => {
  for (const evil of ['https://evil.example/invite/x', '//evil.example/invite/x', '/\\evil.example']) {
    const u = new URL(signupHref(evil, O), O)
    assert.equal(u.origin, O)
    assert.equal(u.searchParams.get('invite_token'), null, evil)
  }
})

test('a crafted invite next never throws: a stray % after the first decode gives plain /signup', () => {
  assert.equal(signupHref('/invite/a%25zz', O), '/signup', 'decodes to /invite/a%zz — a second decode would throw')
  assert.equal(signupHref('/invite/%25', O), '/signup')
})

test('an invite token that holds an encoded % decodes once more, as it always did', () => {
  const u = new URL(signupHref('/invite/a%2525', O), O)
  assert.equal(u.searchParams.get('invite_token'), 'a%')
  assert.equal(new URL(signupHref('/invite/tok%20x', O), O).searchParams.get('invite_token'), 'tok x')
})

const NAME = 'Öre & Co + 100% #1?'
const nextOf = href => safeNext(new URL(href, O).searchParams.get('next'), O)

test('any path survives `next=`, a % or & in it included', () => {
  for (const path of ['/settings', '/devtools?tab=chat&conv=1', createWorkspacePath(NAME), createWorkspacePath(NAME, createWorkspacePath(NAME))])
    assert.equal(nextOf(`/login?next=${nextParam(path)}`), new URL(path, O).pathname + new URL(path, O).search)
})

test('sign-up → "Sign in" keeps the workspace name and the destination', () => {
  const step = new URL(nextOf(loginHref({ workspace: NAME, next: '/devtools?tab=agents' })), O)
  assert.deepEqual([step.pathname, step.searchParams.get('step'), step.searchParams.get('name')], ['/onboarding', 'create', NAME])
  assert.equal(safeNext(step.searchParams.get('next'), O), '/devtools?tab=agents')
  assert.equal(nextOf(loginHref({ next: '/settings' })), '/settings')
  assert.equal(nextOf(loginHref({ invite: 'tok-1', workspace: NAME })), '/invite/tok-1', 'an invitation names its own workspace')
  assert.equal(loginHref({ next: '/devtools' }), '/login')
})

test('sign-in → "Create an account" with a name goes back to a sign-up that makes that workspace, once', () => {
  const login = loginHref({ workspace: NAME, next: '/devtools?tab=agents' })
  const up = new URL(signupHref(new URL(login, O).searchParams.get('next'), O), O)
  assert.equal(up.searchParams.get('workspace'), NAME)
  assert.equal(safeNext(up.searchParams.get('next'), O), '/devtools?tab=agents', 'never the create step: it would make a second one')
  const bare = new URL(signupHref(new URL(loginHref({ workspace: 'Acme' }), O).searchParams.get('next'), O), O)
  assert.equal(bare.search, '?workspace=Acme')
})

test('a name is trimmed and held to 120 characters', () => {
  assert.equal(workspaceNameFrom('  Acme '), 'Acme')
  assert.equal([...workspaceNameFrom('😀'.repeat(130))].length, 120)
  assert.equal(workspaceNameFrom(null), '')
})

test('"Sign in" with no name finishes in the workspace you have; a new account is asked to create or join', () => {
  const next = nextOf(loginHref({ next: '/onboarding' }))
  assert.equal(next, '/onboarding')
  const up = new URL(signupHref(new URL(loginHref({ next }), O).searchParams.get('next'), O), O)
  assert.equal(safeNext(up.searchParams.get('next'), O), '/onboarding?mode=add')
  assert.equal(up.searchParams.get('workspace'), null)
})
