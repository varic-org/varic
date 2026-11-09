// The checklist and the health strip for all five AIs a project can choose — Claude, ChatGPT,
// Gemini, the user's own server on either wire — and a project that chose none
// (ANY_MODEL_PLAN slice 10). The steps are the SERVER'S own answers, written by
// services/backend/devtools/tests/test_vendor_matrix_readiness.py into
// fixtures/vendor_matrix_readiness.json, so a server sentence and the client's decision about
// it are tested as one contract: nothing names Claude for a project that does not run on it,
// a server fix sends a person to My model, and nothing chosen asks for an AI.
//
// Run: node --test test/vendor_matrix.test.mjs

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'vendor-matrix-'))
async function leaf(rel, name) {
  const src = readFileSync(join(here, rel), 'utf8')
  writeFileSync(join(out, name), transformSync(src, { loader: 'ts', format: 'esm' }).code)
  return import(join(out, name))
}
const S = await leaf('../src/pages/DevToolsPage/Onboarding/onboardingState.ts', 'onboardingState.mjs')
const H = await leaf('../src/pages/DevToolsPage/providerHealth.ts', 'providerHealth.mjs')
const MATRIX = JSON.parse(readFileSync(join(here, 'fixtures/vendor_matrix_readiness.json'), 'utf8'))

const VENDORS = ['anthropic', 'openai', 'google', 'endpoint-chat', 'endpoint-messages']
const ON_SERVER = new Set(['endpoint-chat', 'endpoint-messages'])
const CLAUDE = /Claude|Anthropic/

/** A readiness payload the way the route serves it, around the server's own steps. */
function readiness(plane, row) {
  const steps = row.steps.map(s => ({ detail: '', reason: '', action: null, ...s }))
  if (plane === 'local') steps.splice(1, 0, { key: 'repo', state: 'done', title: 'Project folder', detail: '/r', reason: '', action: null })
  else steps.splice(1, 0, { key: 'box', state: 'done', title: 'Your box', detail: '', reason: '', action: null })
  const done = steps.filter(s => s.state === 'done').length
  return { complete: done === steps.length, done_count: done, total: steps.length, poll_s: 5, workspace_id: 1, box: null, steps }
}
const row = (plane, vendor, paid) => MATRIX[plane][`${vendor}:${paid ? 'paid' : 'unpaid'}`]
const cred = r => r.steps.find(s => s.key === 'credentials')

test('the fixture covers every vendor, paid and unpaid, on both planes, and nothing chosen', () => {
  for (const plane of ['cloud', 'local']) {
    for (const v of VENDORS) for (const paid of [true, false]) assert.ok(row(plane, v, paid), `${plane} ${v} ${paid}`)
    assert.ok(MATRIX[plane]['none:unpaid'], plane)
  }
})

test('a paid local project is not gated: setup can start, whatever AI it chose', () => {
  for (const v of VENDORS) {
    const r = readiness('local', row('local', v, true))
    assert.equal(S.modelMissing(r), null, v)
    assert.match(S.allSetLine(r), /is ready|are ready/, v)
  }
})

test('an unpaid local project is gated on ITS AI, in the credentials step’s own words', () => {
  for (const v of VENDORS) {
    const r = readiness('local', row('local', v, false))
    const gate = S.modelMissing(r)
    assert.ok(gate, v)
    assert.equal(gate.title, cred(r).title, v)
    assert.equal(gate.line, `${cred(r).title} first. Setup runs on this project’s AI.`, v)
    // The fix for a server is under My model; for a key, in Settings → AI providers.
    assert.equal(gate.server, ON_SERVER.has(v), v)
    if (v !== 'anthropic') assert.doesNotMatch(gate.line, CLAUDE, v)
  }
})

test('a local project with nothing chosen asks for an AI, not for a key and never for Claude', () => {
  const r = readiness('local', MATRIX.local['none:unpaid'])
  const gate = S.modelMissing(r)
  assert.equal(gate.title, 'Choose this project’s AI')
  assert.equal(gate.server, false)
  assert.doesNotMatch(JSON.stringify(r), CLAUDE)
})

test('a cloud project never gets the local model gate, and its credentials step opens Settings', () => {
  for (const v of [...VENDORS, 'none']) {
    for (const paid of v === 'none' ? [false] : [true, false]) {
      const r = readiness('cloud', MATRIX.cloud[`${v}:${paid ? 'paid' : 'unpaid'}`])
      assert.equal(S.modelMissing(r), null, v)
      const trail = S.trailFor(cred(r))
      assert.equal(trail.kind, 'go', v)
      if (v !== 'anthropic') assert.doesNotMatch(JSON.stringify(r.steps), CLAUDE, v)
    }
  }
})

test('the cloud checklist sends an untested server to My model, where Test server is', () => {
  for (const v of ON_SERVER) {
    const r = readiness('cloud', row('cloud', v, false))
    assert.match(cred(r).detail, /Settings → AI → My model/)
    // `models` is no tab: asked for, it opens the project's Settings › AI on My model (navigation.ts).
    assert.equal(S.trailFor(cred(r)).tab, 'models', v)
  }
})

test('the health strip draws the chosen vendor’s chip only, green exactly when its credential is held', () => {
  const label = v => ({ openai: 'OpenAI', google: 'Gemini' })[v] ?? v
  for (const v of VENDORS) {
    for (const paid of [true, false]) {
      const r = row('cloud', v, paid)
      const vendors = r.harness_providers
      assert.equal(H.showsClaude(vendors), v === 'anthropic', v)
      const chips = H.keyChips(vendors, r.provider_keys_set, r.endpoint_ready)
      if (v === 'anthropic') { assert.deepEqual(chips, [], v); continue }
      assert.equal(chips.length, 1, v)
      assert.equal(chips[0].ok, paid, `${v} paid=${paid}`)
      assert.equal(H.chipLabel(chips[0].vendor, label), ON_SERVER.has(v) ? 'Your server' : `${label(chips[0].vendor)} key`)
    }
  }
})

test('nothing chosen draws no vendor chip at all', () => {
  const r = MATRIX.cloud['none:unpaid']
  assert.deepEqual(r.harness_providers, [])
  assert.equal(H.showsClaude(r.harness_providers), false)
  assert.deepEqual(H.keyChips(r.harness_providers, r.provider_keys_set, r.endpoint_ready), [])
})
