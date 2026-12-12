// CONNECT BY ADDRESS — the stored shape, and the warning that is not a refusal.
//
// Two answers that are invisible when they are wrong. The SHAPE is the row Release 2 reads
// back, decided now while no customer data exists — get it narrow and the fix is rewriting
// records real customers have already saved. The WARNING either fires on every row (noise) or
// on none of the ones that matter (silence), and neither shows up in a screenshot.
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
const out = mkdtempSync(join(tmpdir(), 'by-address-'))
const src = join(here, '../src/pages/DevToolsPage/IntegrationsTab/byAddress.ts')
const file = join(out, 'byAddress.mjs')
writeFileSync(file, transformSync(readFileSync(src, 'utf8'), { loader: 'ts', format: 'esm' }).code)
const A = await import(file)

// ── the shape, settled now ───────────────────────────────────────────────────────

test('an address is stored as {transport, url} — never as a bare url', () => {
  assert.deepEqual(A.byAddressConfig('  https://logs.acme.com/mcp  '),
    { transport: 'http', url: 'https://logs.acme.com/mcp' })
})

test('a row saved from a preset carries its id beside the url; a typed address carries no key at all', () => {
  // `preset` is the fact sheet the address came from. Present it is the row's mark and
  // Browse's "Connected"; absent it is ABSENT — never an empty string a reader has to
  // treat as "none".
  assert.deepEqual(A.byAddressConfig('https://mcp.sentry.dev/mcp', 'sentry'),
    { transport: 'http', url: 'https://mcp.sentry.dev/mcp', preset: 'sentry' })
  assert.deepEqual(Object.keys(A.byAddressConfig('https://x.test/mcp', '')), ['transport', 'url'])
  assert.deepEqual(Object.keys(A.byAddressConfig('https://x.test/mcp')), ['transport', 'url'])
})

test('transport now has two values, and it is INFERRED rather than asked', () => {
  // It looked like a field with one possible value in Release 1 and it never was. Nobody
  // knows their transport, so a picker would ask a user to classify a string a vendor handed
  // them — `/sse` is the convention every hosted server that speaks it uses.
  assert.equal(A.transportFor('https://x.test/mcp'), 'http')
  assert.equal(A.transportFor('https://x.test/sse'), 'sse')
  assert.equal(A.transportFor('https://x.test/sse?tenant=acme'), 'sse')
  assert.equal(A.byAddressConfig('https://x.test/sse').transport, 'sse')
})

test('a command to RUN a server is refused as an address, and says which mistake it is', () => {
  // The likely paste is a vendor's install snippet, because that is what their docs show.
  // "That is not an address varic can read" leaves the reader looking for a typo.
  const problem = A.addressProblem('npx -y @acme/logs-mcp-server')
  assert.match(problem, /command to run a server/i)
  assert.match(problem, /https address/i)
  assert.equal(A.addressProblem('https://logs.acme.com/mcp'), '')
  assert.equal(A.addressProblem('  '), '')
})

test('another protocol is refused as itself, not as a typo', () => {
  assert.match(A.addressProblem('wss://logs.acme.com/mcp'), /another protocol/i)
  assert.match(A.addressProblem('stdio://mongodb-mcp'), /another protocol/i)
})

test('the integration key has no registry row, so the row lands as `stored`', () => {
  // `Connection.integration` is a bare CharField with NO `choices` on either plane, which is
  // what makes a customer's own server a ROW rather than a release. Nothing in the registry
  // answers for this key, so `can_check` is false and the sentence is the honest one that was
  // already written — never a fake checker.
  assert.equal(A.BY_ADDRESS_ID, 'http')
})

// ── headers ──────────────────────────────────────────────────────────────────────

test('headers parse one per line, Name: value', () => {
  assert.deepEqual(A.parseHeaders('Authorization: Bearer abc\nX-Tenant: acme'),
    { Authorization: 'Bearer abc', 'X-Tenant': 'acme' })
})

test('a value containing a colon survives — a URL or a timestamp is a normal header value', () => {
  assert.deepEqual(A.parseHeaders('X-Origin: https://acme.com:8443/x'),
    { 'X-Origin': 'https://acme.com:8443/x' })
})

test('a stray line is skipped, never a reason to reject the whole form', () => {
  // A header box is a place people paste. Refusing the form over one bad line is a worse
  // answer than ignoring it.
  assert.deepEqual(A.parseHeaders('\n  \nnonsense\nA: b\n: novalue\nC:\n'), { A: 'b' })
})

// ── the warning, and the fact that it is only a warning ──────────────────────────

test('localhost on a CLOUD project warns that it will not be saved', () => {
  const w = A.addressWarning('http://localhost:8080/x', false)
    assert.match(w, /will not be saved/, 'the cloud backend refuses it; the warning must not promise a save')
})

test('localhost on a LOCAL project is the normal case and says nothing', () => {
  assert.equal(A.addressWarning('http://localhost:8080/x', true), '')
})

test('every on-this-machine spelling is caught, not just the word localhost', () => {
  for (const url of ['http://127.0.0.1:9/x', 'http://[::1]:9/x', 'http://0.0.0.0:9/x',
                     'http://mac.local/x']) {
    assert.notEqual(A.addressWarning(url, false), '', url)
  }
})

test('a real host never warns', () => {
  assert.equal(A.addressWarning('https://logs.acme.com/mcp', false), '')
})

test('an unreadable address produces no warning — that is the form field’s job', () => {
  // Two different failures. "Not an address at all" is refused by the form before this is
  // asked; "an address your runs cannot reach" is this. Answering both here would mean the
  // warning line and the error line said the same thing twice.
  assert.equal(A.addressWarning('not a url', false), '')
  assert.equal(A.addressWarning('', false), '')
})

test('Save asks the server about a sign-in only for a typed address with no headers', () => {
  assert.equal(A.probesBeforeSave(false, '', true), true)
  assert.equal(A.probesBeforeSave(false, '  ', true), true)
  assert.equal(A.probesBeforeSave(false, 'Authorization: Bearer x', true), false)
  assert.equal(A.probesBeforeSave(true, '', true), false)
  assert.equal(A.probesBeforeSave(false, '', false), false)
})
