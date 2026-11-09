// The server's own sentence, off a raw-fetch stream that came back non-2xx (D4).
//
// The bug this pins: `streamDevConsul` answered EVERY non-2xx with 'Dev Consul request
// failed. Please try again.' The two failures that matter are raised by the server as
// non-2xx — 503 'The council cannot convene… This is a deployment problem, not something
// to retry' (the .claude mount is missing on this deploy) and 400 'No <vendor>
// credential…' — so the one state the council was built to make visible rendered as a
// transient blip, and the advice was to do the one thing that can never work.
//
// Pure on purpose, in this app's `node --test test/` convention (see
// credential_live.test.mjs): esbuild strips the types off the leaf and node's built-in
// runner executes it. The reader itself takes anything with .json(), so the Response
// shapes below are the real thing minus the socket.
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
const out = mkdtempSync(join(tmpdir(), 'response-detail-test-'))

const load = async (src, name) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(readFileSync(join(here, src), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const { responseDetail } = await load('../src/utils/apiError.ts', 'apiError.mjs')

const FALLBACK = 'Dev Consul request failed. Please try again.'
const res = (body) => ({ json: async () => body })
const notJson = () => ({ json: async () => { throw new SyntaxError('Unexpected token <') } })

// ── the two sentences the council actually raises ────────────────────────────

test('the 503 deployment failure reaches the person, not "try again"', async () => {
  const sentence = 'The council cannot convene: no .claude directory is mounted. '
    + 'This is a deployment problem, not something to retry.'
  assert.equal(await responseDetail(res({ detail: sentence }), FALLBACK), sentence)
})

test('the 400 missing-credential failure reaches the person too', async () => {
  const sentence = 'No anthropic credential is configured for this project.'
  assert.equal(await responseDetail(res({ detail: sentence }), FALLBACK), sentence)
})

// ── and the fallback is kept for everything that is not a sentence ────────────

test('a body that is not JSON falls back (a proxy HTML page, an empty 502)', async () => {
  assert.equal(await responseDetail(notJson(), FALLBACK), FALLBACK)
})

test('a NON-STRING detail falls back rather than rendering [object Object]', async () => {
  // The type-lie extractError was written against, arriving here by the other door.
  assert.equal(await responseDetail(res({ detail: { code: 503 } }), FALLBACK), FALLBACK)
  assert.equal(await responseDetail(res({ detail: null }), FALLBACK), FALLBACK)
})

test('an empty or blank detail is not a sentence', async () => {
  assert.equal(await responseDetail(res({ detail: '' }), FALLBACK), FALLBACK)
  assert.equal(await responseDetail(res({ detail: '   ' }), FALLBACK), FALLBACK)
})

test('the older hand-rolled {error} shape is read too, exactly like extractError', async () => {
  assert.equal(await responseDetail(res({ error: 'stream already shipped' }), FALLBACK),
    'stream already shipped')
})

test('detail wins over error when a body carries both', async () => {
  assert.equal(await responseDetail(res({ detail: 'a', error: 'b' }), FALLBACK), 'a')
})

test('a 422 validation list reads as the validator’s own sentence (e2e #2 create modal)', async () => {
  // Cloud create without a repository: ninja answers
  // {detail: [{msg: 'Value error, github_repo is required for cloud projects', …}]} and the
  // modal said only "Failed to create project".
  const { extractError } = await load('../src/utils/apiError.ts', 'apiError422.mjs')
  const body = { detail: [{ type: 'value_error', loc: ['body', 'payload'], msg: 'Value error, github_repo is required for cloud projects' }] }
  assert.equal(extractError({ response: { data: body } }, FALLBACK), 'github_repo is required for cloud projects')
  assert.equal(await responseDetail(res(body), FALLBACK), 'github_repo is required for cloud projects')
  assert.equal(extractError({ response: { data: { detail: [{ loc: [] }] } } }, FALLBACK), FALLBACK)
})

// ── the regression guard ─────────────────────────────────────────────────────
// The finding was not that the helper was wrong — there was no helper. It was that ONE
// stream reader rejected a response without ever opening the body, and it stayed that way
// through every review because nothing held the readers against each other. This does. A
// fixed path, not a glob: if the file moves, this fails loudly instead of asserting over
// an empty haystack (CODEBASE_RULEBOOK.md, "Custom conventions").
//
// THE REAL INVARIANT IS THE EQUALITY BELOW, not the floor. The floor only catches the
// haystack going empty — a moved file, or a reader rewritten into a shape this regex no
// longer sees. It was 4 until the preview feature was removed, which took two of its
// readers (twin refresh and the generate/sync/capture/verify family) with it.

test('EVERY stream reader reads the server sentence before it despairs', () => {
  const src = readFileSync(join(here, '../src/services/devtoolsService/streamingApi.ts'), 'utf8')
  const rejections = src.match(/!res\.ok \|\| !res\.body/g) ?? []
  const reads = src.match(/responseDetail\(res,/g) ?? []
  assert.ok(rejections.length >= 3, `expected the stream readers to still be here, found ${rejections.length}`)
  assert.equal(reads.length, rejections.length,
    'a non-2xx branch that does not call responseDetail() is throwing away the server\'s own words')
})
