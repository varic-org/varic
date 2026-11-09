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
const { signupHref } = await import(join(outDir, 'signupHref.mjs'))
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
