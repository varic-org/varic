// NAMING THE MODEL, for the server that will not name it for you.
//
// The connect form is built around a listing: `GET /v1/models` is what spares everyone typing
// a model id, and the pane's whole copy ("Found 2 models: …") is written from it. A vendor
// Anthropic-compatible endpoint has no such route — it serves `/v1/messages` and nothing else,
// measured on a real host, where `/anthropic/v1/models` 404s while `/v1/models` 401s.
//
// So the form grows ONE more field, and the three things that can go wrong with it are what
// this file pins:
//
//   1. THE NAME NEVER REACHES THE TEST. The start call carries it in the body, and a call that
//      dropped it would test with no model, get the refusal, and show a field asking for what
//      it was already given.
//   2. THE FORM CANNOT SEE THE ONE REFUSAL IT CAN FIX. `needs_model` is a FIELD on the run,
//      not a phrase inside the sentence, and a body missing it floors to false.
//   3. THE FIELD IS SHOWN TO EVERYONE, because the model is what gets tested.
//
// The service is EXECUTED (endpoint_bridge.test.mjs's technique — the axios import swapped for
// a recorder). What only a component could run is asserted on the source, which is as far as a
// repo with no component test runner goes.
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
const read = (rel) => readFileSync(join(here, rel), 'utf8')
const { transformSync } = createRequire(import.meta.url)('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'endpoint-model-name-test-'))

const load = async (src, name, edit = (s) => s) => {
  const file = join(outDir, name)
  writeFileSync(file, transformSync(edit(read(src)), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const HARNESS = `
const api = {
  get: (url) => { sent.push({ method: 'get', url }); return Promise.resolve({ data: {} }) },
  put: (url, body) => { sent.push({ method: 'put', url, body }); return Promise.resolve({ data: {} }) },
  post: (url, body) => { sent.push({ method: 'post', url, body }); return Promise.resolve({ data: {} }) },
  delete: (url) => { sent.push({ method: 'delete', url }); return Promise.resolve({ data: {} }) },
}
`
await load('../src/utils/runnerStatus.ts', 'runnerStatus.mjs')
const { endpointService, sent } = await load(
  '../src/services/endpointService.ts',
  'endpointService.mjs',
  (src) => 'export const sent = []\n' + src
    .replace("import api from './axios'", HARNESS)
    .replace("import { teamService } from './teamService'", 'const teamService = {}')
    .replace("from '../utils/runnerStatus'", "from './runnerStatus.mjs'")
    .replace(/^export \* from '\.\/endpointTypes'$/m, '')
    .replace(/^import type \{[\s\S]*?\} from '\.\/endpointTypes'$/m, ''),
)

const NAMED = 'kimi-k2-0905-preview'
const IN = { base_url: 'https://api.vendor.example/anthropic', token: 'sk-k', model: NAMED }

// ── 1. the name reaches the test ─────────────────────────────────────────────

test('the start call carries the model name the user typed, with or without a project', async (t) => {
  t.after(() => { sent.length = 0 })
  globalThis.window = {}
  t.after(() => { delete globalThis.window })
  await endpointService.startChecks(7, IN)
  await endpointService.startChecks(null, IN)
  assert.deepEqual(sent.map(c => [c.url, c.body.model]), [
    ['/api/devtools/projects/7/endpoint/checks/', NAMED],
    ['/api/devtools/endpoint/checks/', NAMED],
  ])
})

test('the HTTP save carries it too — the save re-probes with the same inputs', async (t) => {
  // A save that dropped the name would refuse the very connection Test had just approved.
  t.after(() => { sent.length = 0 })
  globalThis.window = {}
  t.after(() => { delete globalThis.window })
  await endpointService.save(7, IN)
  assert.equal(sent.at(-1).body.model, NAMED)
})

// ── 2. the refusal the form can act on ───────────────────────────────────────

test('needs_model rides back off the run', async (t) => {
  t.after(() => { sent.length = 0 })
  globalThis.window = {}
  t.after(() => { delete globalThis.window })
  const run = await endpointService.checks('r1', 0)
  // The recorder answers `{}`: the flag floors to FALSE rather than undefined.
  assert.equal(run.needs_model, false)
  assert.equal(typeof run.needs_model, 'boolean', 'undefined would render a field on chance')
})

test('the wire field is DECLARED required, so the hand-enumerated lane cannot drop it', () => {
  // `runOf` enumerates this shape by hand, so an OPTIONAL field would let the enumeration
  // compile while dropping it. `embedding_models`' rule, one field over.
  const types = read('../src/services/endpointTypes.ts')
  assert.match(types, /^\s*needs_model: boolean$/m, 'needs_model is optional or missing')
  // …and the request field really is optional, because almost every server lists its models
  // and asking everyone to fill this in would be a worse form for the sake of a rare case.
  assert.match(types, /^\s*model\?: string$/m, 'the request model field must be optional')
  const service = read('../src/services/endpointService.ts')
  assert.match(service, /needs_model: res\.needs_model \?\? false/,
    'runOf must floor needs_model, not pass undefined into a boolean')
})

// ── 3. the field appears when it is useful, and not before ───────────────────

test('the form always offers the model field, because the model is what gets tested', () => {
  // Changed with Test server (R552, Ashwani 2026-10-18): the button tests THE GIVEN MODEL, so
  // the field is no longer a second step a probe unlocks. Blank still works — the run tests
  // the first chat model the server lists and says so — and once a run has listed the
  // server's models the field becomes a picker of them.
  const SRC = read('../src/components/ConnectProvider/server/ConnectForm.tsx')
  assert.doesNotMatch(SRC, /\{needsModel && \(/, 'the model field is hidden behind a probe again')
  assert.match(SRC, /chatModels\(run\)/, 'the picker is not filled from the run\'s listing')
  // The name rides on the test call, and the save sends exactly what the run tested — the
  // run it stands on is bound to that name (R553).
  assert.equal([...SRC.matchAll(/model: model\.trim\(\)/g)].length, 1,
    'the model name must ride on the test call')
  assert.match(SRC, /\.\.\.checks\.tested, check_run_id/, 'the save must send what was tested')
})

test('the copy leads with what the reader does, and names no products', () => {
  // The rule this feature was corrected into three times. Three wordings were rejected for
  // naming Anthropic or listing five programs; what the reader needs is the action.
  // Read off the NAMED CONSTANTS rather than out of the JSX, because that is where this
  // copy has to live: one home per string in the file that owns it, so an edit is one edit.
  const SRC = read('../src/components/ConnectProvider/server/ConnectForm.tsx')
  const model = [...SRC.matchAll(/^const MODEL_[A-Z_]+ = '([^']+)'$/gm)].map(m => m[1])
  assert.equal(model.length, 2, 'the model field copy is not two named constants')
  for (const line of model) {
    for (const product of ['Anthropic', 'Ollama', 'vLLM', 'LM Studio', 'llama.cpp', 'DeepSeek',
      'Kimi', 'Moonshot', 'GLM', 'OpenAI']) {
      assert.ok(!line.includes(product), `${product} named in "${line}"`)
    }
    for (const protocol of ['/v1/', 'Messages API', 'endpoint', 'HTTP', '404']) {
      assert.ok(!line.includes(protocol), `protocol detail in "${line}"`)
    }
  }
})
