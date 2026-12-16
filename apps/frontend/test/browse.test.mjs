// Browse connections — the rules behind the dialog, executed rather than eyeballed.
//
// Four answers, each invisible when wrong: a search that misses a word a card advertises is
// a card nobody finds; a "Connected" keyed on the wrong field lies in both directions; a
// placeholder that says "1 integrations" is a form that cannot count; and a header composed
// with its prefix missing or doubled is a token the server refuses on a row that reads
// "Saved" forever.
//
// Pure-logic tests in the frontend's `node --test test/` convention (see by_address.test.mjs).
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
const out = mkdtempSync(join(tmpdir(), 'browse-'))
const src = join(here, '../src/pages/DevToolsPage/IntegrationsTab/browse.ts')
const file = join(out, 'browse.mjs')
writeFileSync(file, transformSync(readFileSync(src, 'utf8'), { loader: 'ts', format: 'esm' }).code)
const B = await import(file)

// The shape `integrations.catalog.describe()` serves — a preset is copy, whole.
const SENTRY = {
  id: 'sentry', name: 'Sentry', blurb: 'Errors and issues from your Sentry projects.',
  url: 'https://mcp.sentry.dev/mcp', address_help: 'Add /your-org after /mcp to limit it to one organization.',
  token_label: 'Sentry auth token', token_header: 'Authorization', token_prefix: 'Sentry-Bearer ',
  token_help: 'Sentry → Settings → Auth Tokens. Needs org:read and project:read.',
  search: 'sentry errors issues',
}
const DATADOG = { ...SENTRY, id: 'datadog', name: 'Datadog', search: 'datadog logs metrics' }

const row = (over) => ({
  id: 1, integration: 'http', name: 'row', public_config: {}, secret_keys: [],
  acts: true, state: 'stored', can_check: false, enabled: true, ...over,
})

// ── search ───────────────────────────────────────────────────────────────────────

test('an empty query leaves every card, in the order the catalog served them', () => {
  assert.deepEqual(B.filterPresets([SENTRY, DATADOG], ''), [SENTRY, DATADOG])
  assert.deepEqual(B.filterPresets([SENTRY, DATADOG], '   '), [SENTRY, DATADOG])
})

test('a query matches the search words and the name, case-folded, as a substring', () => {
  assert.deepEqual(B.filterPresets([SENTRY, DATADOG], 'sen').map(p => p.id), ['sentry'])
  assert.deepEqual(B.filterPresets([SENTRY, DATADOG], 'ISSUES').map(p => p.id), ['sentry'])
  assert.deepEqual(B.filterPresets([SENTRY, DATADOG], 'Datadog').map(p => p.id), ['datadog'])
})

test('a query nothing advertises leaves nothing — the empty state, never the whole list', () => {
  assert.deepEqual(B.filterPresets([SENTRY], 'datadog'), [])
  assert.deepEqual(B.filterPresets([], 'sentry'), [])
})

// ── connected ────────────────────────────────────────────────────────────────────

test('a row Browse saved marks its preset Connected; a by-address row marks nothing', () => {
  const ids = B.connectedPresetIds([
    row({ id: 1, public_config: { url: 'https://mcp.sentry.dev/mcp', preset: 'sentry' } }),
    row({ id: 2, public_config: { url: 'https://logs.acme.com/mcp' } }),
    row({ id: 3, integration: 'github', public_config: { repo: 'o/r' } }),
  ])
  assert.deepEqual([...ids], ['sentry'])
})

test('a blank or non-string preset is no preset', () => {
  const ids = B.connectedPresetIds([
    row({ id: 1, public_config: { url: 'https://x.example', preset: '' } }),
    row({ id: 2, public_config: { url: 'https://y.example', preset: 7 } }),
    row({ id: 3, public_config: null }),
  ])
  assert.equal(ids.size, 0)
})

test('a second row for the same preset is still one Connected — and it is allowed', () => {
  const ids = B.connectedPresetIds([
    row({ id: 1, public_config: { url: 'https://mcp.sentry.dev/mcp/acme', preset: 'sentry' } }),
    row({ id: 2, public_config: { url: 'https://mcp.sentry.dev/mcp/globex', preset: 'sentry' } }),
  ])
  assert.deepEqual([...ids], ['sentry'])
})

// ── the search box ───────────────────────────────────────────────────────────────

test('the placeholder counts what the catalog served, singular and plural', () => {
  assert.equal(B.searchPlaceholder(1), 'Search 1 integration')
  assert.equal(B.searchPlaceholder(2), 'Search 2 integrations')
  assert.equal(B.searchPlaceholder(0), 'Search 0 integrations')
})

test('before the catalog answers the placeholder promises no number', () => {
  assert.equal(B.searchPlaceholder(null), 'Search integrations')
})

// ── the header a preset composes ─────────────────────────────────────────────────

test('the token travels in the preset\'s header, behind its prefix, in the box\'s Name: value shape', () => {
  // Exactly what a person would have pasted into the headers box by hand, so the save path
  // is the same one — `parseHeaders` reads it, the dict lands as the `headers` secret.
  assert.equal(B.presetHeaders(SENTRY, 'sntrys_abc'), 'Authorization: Sentry-Bearer sntrys_abc')
})

test('a token is trimmed and the prefix is never doubled or dropped', () => {
  assert.equal(B.presetHeaders(SENTRY, '  sntrys_abc \n'), 'Authorization: Sentry-Bearer sntrys_abc')
  assert.equal(B.presetHeaders({ ...SENTRY, token_prefix: '' }, 'tok'), 'Authorization: tok')
  assert.equal(B.presetHeaders({ ...SENTRY, token_header: 'X-Api-Key', token_prefix: '' }, 'k'), 'X-Api-Key: k')
})

test('a token with a space or a line break inside it is refused, not cut at the break', () => {
  // A paste that wrapped: `parseHeaders` splits the composed line on the newline, so the
  // header would carry only the first piece and the row would read "Saved" while the server
  // refused every step. Whitespace around it is fine — that is trimmed.
  assert.equal(B.tokenProblem(SENTRY, 'sntrys_abc'), '')
  assert.equal(B.tokenProblem(SENTRY, '  sntrys_abc \n'), '')
  assert.equal(B.tokenProblem(SENTRY, ''), 'Paste your Sentry auth token.')
  assert.equal(B.tokenProblem(SENTRY, '   '), 'Paste your Sentry auth token.')
  const cut = 'That Sentry auth token has a space or line break in it — paste it as one line.'
  assert.equal(B.tokenProblem(SENTRY, 'sntrys_ab\nc'), cut)
  assert.equal(B.tokenProblem(SENTRY, 'sntrys_ab\r\nc'), cut)
  assert.equal(B.tokenProblem(SENTRY, 'sntrys ab'), cut)
  assert.equal(B.tokenProblem(SENTRY, 'sntrys_ab\tc'), cut)
})

// ── copy from the catalog, never from the component ─────────────────────────────

test('the blank-token error and the help name the field by the preset\'s own label', () => {
  assert.equal(B.tokenError(SENTRY), 'Paste your Sentry auth token.')
  assert.equal(B.tokenError({ ...SENTRY, token_label: 'Datadog API key' }), 'Paste your Datadog API key.')
  assert.equal(B.tokenHelp(SENTRY),
    'Sentry → Settings → Auth Tokens. Needs org:read and project:read. Stored as a secret and never shown again.')
})

// ── the customer's own server: no credential, reached before Save ────────────────

const CUBEAPM = {
  ...SENTRY, id: 'cubeapm', name: 'CubeAPM', url: '', address_placeholder: 'http://cubeapm.internal:3140/mcp',
  token_label: '', token_header: '', token_prefix: '', token_help: '', auth_modes: ['none'],
}

test('only a preset marked none skips the token field', () => {
  assert.equal(B.takesToken(CUBEAPM), false)
  assert.equal(B.takesToken({ ...SENTRY, auth_modes: ['oauth', 'token'] }), true)
  assert.equal(B.takesToken({ ...SENTRY, auth_modes: ['token'] }), true)
  // An older catalog with no auth_modes is the token form it always was.
  assert.equal(B.takesToken(SENTRY), true)
})

test('an unreached server names the host, its reason once, and where the fix lives', () => {
  const got = B.reachProblem('10.0.0.5:3140', 'connection refused.')
  assert.ok(got.startsWith('Varic couldn’t reach 10.0.0.5:3140: connection refused. If it is on a private network'))
  assert.match(got, /private network allowlist\.$/)
  assert.ok(B.reachProblem('h', '').startsWith('Varic couldn’t reach h. If'))
})
