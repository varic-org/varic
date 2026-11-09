// THE CREATE WIZARD'S CREDENTIAL MUST REACH THE REQUEST IT PROMISED TO REACH.
//
// This is the failure these tests exist for, observed on uat 2026-09-25: a user added an
// Anthropic key while creating a cloud project, the wizard raised no warning, the project
// was created — and the server got no key at all. `agentbuilder_connection` held one row
// (GitHub) and nothing else, so the first thing the user saw was "Stopped — needs
// credentials" in a console that has no control to fix it.
//
// The cause was TWO RULES for one question. `willDeliver` — which draws the "added but not
// set up" banner and the harness picker's connected vendors — answered from the row's
// STATUS, while the submit payload answered from its VALUE. Where they disagreed the screen
// said connected and the body carried nothing, and no gate anywhere compared the two.
//
// So the rule pinned here is not "the regex is right". It is: WHAT THE SCREEN CLAIMS AND
// WHAT THE BODY CARRIES ARE THE SAME FUNCTION. A future split that reintroduces a second
// opinion fails on `rowDelivers` and `payloadCredential` disagreeing, whatever the shapes.
//
// `providers.ts` is a REACT-FREE LEAF with one type-only import, so esbuild strips the
// types and node's built-in runner executes the real code (the pattern
// project_step_gate.test.mjs established). This is not a source assertion.
//
// Run: npm test -w apps/frontend

import { loadTs } from '../test-support/ts_bundle.mjs'
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'cred-delivery-test-'))

async function load(rel, name) {
  const file = join(outDir, name)
  writeFileSync(file, transformSync(readFileSync(join(here, rel), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const P = await loadTs('../src/components/ProviderConnections/providers.ts')

const CLOUD = true
const LOCAL = false

/** A real Anthropic API key's shape, and a real subscription token's. Neither is a secret:
 *  both are the published prefixes plus filler. */
const API_KEY = 'sk-ant-api03-AAAAAAAAAAAAAAAAAAAAAA'
const OAT = 'sk-ant-oat01-BBBBBBBBBBBBBBBBBBBB'
const OPENAI_KEY = 'sk-CCCCCCCCCCCCCCCCCCCCCCCC'

const row = (over = {}) => ({ kind: 'anthropic', status: 'token', token: API_KEY, ...over })

// ── The invariant. Everything below is a case of this one. ────────────────────────────

test('a row that reads as delivering always puts something where the project can get it', () => {
  // Every reachable row shape, crossed with both planes. `rowDelivers` true must mean
  // EITHER the body carries a value OR MAIN holds one — never neither.
  const statuses = ['staged', 'connecting', 'paste', 'saving', 'connected', 'token', 'failed']
  const tokens = ['', API_KEY, OAT, 'nonsense']
  const prevs = [undefined, 'connected', 'token']
  for (const isCloud of [CLOUD, LOCAL]) {
    for (const kind of ['anthropic', 'openai', 'google']) {
      for (const status of statuses) {
        for (const token of tokens) {
          for (const prev of prevs) {
            const r = { kind, status, token, prev }
            const sealedInMain = !isCloud
              && (status === 'connected' || (status === 'paste' && prev === 'connected'))
            if (!P.rowDelivers(r, isCloud)) continue
            assert.ok(
              sealedInMain || P.payloadCredential(r, isCloud) !== '',
              `claims delivery but nothing arrives: ${JSON.stringify({ isCloud, r })}`,
            )
          }
        }
      }
    }
  }
})

// ── The uat failure, as a case ─────────────────────────────────────────────────────────

test('a saved Anthropic key on the cloud flow reaches the request body', () => {
  assert.equal(P.payloadCredential(row(), CLOUD), API_KEY)
  assert.equal(P.rowDelivers(row(), CLOUD), true)
})

test('a key typed but never saved still reaches the body — we do not discard it on Create', () => {
  const r = row({ status: 'paste' })
  assert.equal(P.payloadCredential(r, CLOUD), API_KEY)
  assert.equal(P.rowDelivers(r, CLOUD), true)
})

test('a browser sign-in does NOT read as connected on cloud — cloud cannot use a subscription', () => {
  // The transport already refuses to START one on cloud. This is the second door: a row
  // that reached `connected` any other way must not report a credential cloud can spend.
  const r = row({ status: 'connected', token: undefined })
  assert.equal(P.rowDelivers(r, CLOUD), false)
  assert.equal(P.payloadCredential(r, CLOUD), '')
})

test('a browser sign-in DOES deliver on desktop — MAIN seals it after Create', () => {
  const r = row({ status: 'connected', token: undefined })
  assert.equal(P.rowDelivers(r, LOCAL), true)
  // Nothing travels in the body; that is delivery all the same.
  assert.equal(P.payloadCredential(r, LOCAL), '')
})

test('a paste lane opened over a sign-in keeps delivering on desktop, never on cloud', () => {
  const r = row({ status: 'paste', prev: 'connected', token: '' })
  assert.equal(P.rowDelivers(r, LOCAL), true)
  assert.equal(P.rowDelivers(r, CLOUD), false)
})

test('a paste lane opened over a pasted key and then EMPTIED delivers nothing, and says so', () => {
  // The old `!!r.prev` rule called this delivered. Nothing was in MAIN and the cleared
  // field went to the server as nothing — the silent drop, one row over.
  const r = row({ status: 'paste', prev: 'token', token: '' })
  assert.equal(P.payloadCredential(r, CLOUD), '')
  assert.equal(P.rowDelivers(r, CLOUD), false)
})

// ── Wrong credential for the plane ─────────────────────────────────────────────────────

test('a subscription token pasted into cloud is not delivered, and is named', () => {
  const r = row({ token: OAT })
  assert.equal(P.payloadCredential(r, CLOUD), '')
  assert.equal(P.rowDelivers(r, CLOUD), false)
  assert.match(P.credRejection('anthropic', OAT, CLOUD), /subscription token/i)
})

test('an API key pasted into desktop is not delivered, and is named', () => {
  const r = row({ token: API_KEY })
  assert.equal(P.payloadCredential(r, LOCAL), '')
  assert.match(P.credRejection('anthropic', API_KEY, LOCAL), /sk-ant-oat01/)
})

test('Gemini is key-only on BOTH planes — the subscription shape never judges it', () => {
  const key = 'AIzaDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDDD'
  assert.equal(P.credShapeOk('google', key, CLOUD), true)
  assert.equal(P.credShapeOk('google', key, LOCAL), true)
  assert.equal(P.credRejection('google', key, LOCAL), null)
})

test('the wrong vendor’s key is refused by name, not by "invalid"', () => {
  assert.match(P.credRejection('openai', API_KEY, CLOUD), /Anthropic key/i)
  assert.equal(P.credShapeOk('openai', OPENAI_KEY, CLOUD), true)
})

// ── Nothing to send ────────────────────────────────────────────────────────────────────

test('an absent row, an empty field and a mid-flight row all deliver nothing', () => {
  assert.equal(P.payloadCredential(undefined, CLOUD), '')
  assert.equal(P.payloadCredential(row({ token: '   ' }), CLOUD), '')
  assert.equal(P.payloadCredential(row({ status: 'saving' }), CLOUD), '')
  assert.equal(P.payloadCredential(row({ status: 'staged', token: undefined }), CLOUD), '')
  assert.equal(P.rowDelivers(row({ status: 'failed', token: '' }), CLOUD), false)
})

test('whitespace around a pasted key is trimmed, not treated as a different key', () => {
  assert.equal(P.payloadCredential(row({ token: `  ${API_KEY}\n` }), CLOUD), API_KEY)
})
