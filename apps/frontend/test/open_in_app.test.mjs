// Every web page that opens the desktop app fires the SAME scheme url the SAME way — this
// pins the leaf both OpenInAppPage and ExtensionConnectPage build it from, so neither page
// owns a `varic://` literal or its own settle timer (useOpenInApp wraps the timer; it is
// React and has no harness here — covered by hand).
//
// Pure-logic tests in the frontend's `node --test test/` convention (see deep_link.test.mjs):
// esbuild strips the types and node's built-in runner executes.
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
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'open-in-app-test-'))

const load = async (src, name) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(readFileSync(join(here, src), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const { schemeUrl, connectUrl, appScheme, SETTLE_MS, displayableOrigin, displayableRun } = await load(
  '../src/utils/openInApp.ts',
  'openInApp.mjs',
)

test('no query opens the bare scheme — no dangling ?', () => {
  assert.equal(schemeUrl(''), 'varic://open')
})

test('the query is forwarded verbatim — no re-encoding, nothing dropped', () => {
  assert.equal(schemeUrl('a=1&b=2'), 'varic://open?a=1&b=2')
  assert.equal(schemeUrl('run=9&conv=abc%20def'), 'varic://open?run=9&conv=abc%20def')
})

test('a query that already carries its ? is not doubled', () => {
  // location.search arrives with the ?, URLSearchParams.toString() without — both callers
  // must land on the same url. Exactly one is stripped: a second ? is the caller's own.
  assert.equal(schemeUrl('?a=1'), 'varic://open?a=1')
  assert.equal(schemeUrl('??a=1'), 'varic://open??a=1')
})

// A server's "Open in Varic app": the one connect url, its origin encoded as the one `server`
// key the desktop's parseConnect reads (apps/desktop/test/deeplink.test.js).
test('the connect url carries the server origin, encoded, as its only key', () => {
  const url = connectUrl('https://varic.acme.com:8443')
  assert.equal(url, 'varic://connect?server=https%3A%2F%2Fvaric.acme.com%3A8443')
  assert.equal(new URL(url).searchParams.get('server'), 'https://varic.acme.com:8443')
  assert.equal(new URL(connectUrl('https://a.example&server=https://evil.example')).searchParams.getAll('server').length, 1)
})

// Each server hands its links to ITS app: uat.varic.ai's config.js names `varic-uat` (Varic UAT
// installs beside Varic), a server that names none means `varic` (40-varic-site.sh).
test('the scheme is the one this server\'s config.js names, `varic` otherwise', () => {
  assert.equal(appScheme({ desktopScheme: 'varic-uat' }), 'varic-uat')
  assert.equal(schemeUrl('a=1', { desktopScheme: 'varic-uat' }), 'varic-uat://open?a=1')
  assert.equal(connectUrl('https://a.example', undefined, 12), 'varic://connect?server=https%3A%2F%2Fa.example&workspace=12')
  assert.equal(connectUrl('https://a.example', { desktopScheme: 'varic-uat' }), 'varic-uat://connect?server=https%3A%2F%2Fa.example')
  for (const cfg of [undefined, {}, { webOperator: true }, { desktopScheme: '' }]) {
    assert.equal(appScheme(cfg), 'varic', JSON.stringify(cfg))
  }
})

test('a scheme that is not a Varic app\'s is never fired', () => {
  for (const bad of ['javascript', 'https', 'varic-UAT', 'varic-', 'varic-uat:', 'xvaric', 42]) {
    assert.equal(appScheme({ desktopScheme: bad }), 'varic', String(bad))
  }
})

test('the settle window is the one every page shares', () => {
  assert.equal(SETTLE_MS, 2000)
})

// /open is a signed-out first-party page, and it prints what the link said. Forwarding stays
// verbatim (the desktop parser is the boundary); DISPLAY is gated on the same rule that
// parser applies — apps/desktop/test/deeplink.test.js pins the other side.
test('an origin is shown only in the exact shape the desktop parser accepts', () => {
  const atCeiling = 'https://' + ['a'.repeat(63), 'a'.repeat(63), 'a'.repeat(62), 'a'].join('.')
  const overCeiling = 'https://' + ['a'.repeat(63), 'a'.repeat(63), 'a'.repeat(63), 'a'].join('.')
  assert.equal(atCeiling.length, 200)
  assert.equal(overCeiling.length, 201)
  for (const ok of ['https://shop.example.com', 'http://localhost:8899', 'https://a.b:65535', atCeiling]) {
    assert.equal(displayableOrigin(ok), ok)
  }
  for (const bad of [
    'Your account is locked, call https://evil.example now', // a stranger's sentence
    'https://Shop.example.com', // uppercase host
    'https://shop.example.com/cart', // path
    'https://a@b.c', // userinfo
    overCeiling,
    'https://a.b:0',
    'https://a.b:99999',
    'https://a..b',
    '',
    null,
  ]) {
    assert.equal(displayableOrigin(bad), null, String(bad))
  }
})

test('a run id is shown only in the shape the desktop parser accepts', () => {
  assert.equal(displayableRun('wr_12ab'), 'wr_12ab')
  assert.equal(displayableRun('x y'), null)
  assert.equal(displayableRun('a'.repeat(65)), null)
  assert.equal(displayableRun(''), null)
  assert.equal(displayableRun(null), null)
})

test('after sign-in or an invite, "Open varic" names this server and the workspace, not a bare open', () => {
  const page = readFileSync(join(here, '../src/pages/GetVaricPage.tsx'), 'utf8')
  assert.match(page, /connectUrl\(window\.location\.origin, undefined, workspace\?\.id\)/)
  assert.match(page, /pickActiveWorkspace/)
})
