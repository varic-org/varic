// The "Your server" pane's decision layer — the answers a screenshot cannot check.
//
// `endpointState.ts` decides:
//
//   1. THAT A FAILED READ IS NOT AN EMPTY ONE. `load_error` and `disconnected` look similar
//      and mean opposite things: one is a finished answer with a next step, the other is a
//      question. Folding them would put the connect form in front of someone whose save
//      nobody could confirm.
//   2. THAT NOTHING HERE JUDGES A URL. The guard on the server owns that rule; a second
//      opinion in TypeScript would refuse addresses the save accepts, and vice versa.
//
// The module is a REACT-FREE LEAF with one type-only import, so esbuild strips the types and
// node's built-in runner executes the real code (the pattern credential_state.test.mjs
// established). This is not a source assertion.
//
// Run: npm test -w apps/frontend

import { bundleTo, loadTs } from '../test-support/ts_bundle.mjs'
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'endpoint-state-test-'))

const load = async (src, name, edit = (s) => s) => {
  const file = join(out, name)
  writeFileSync(file, edit(transformSync(readFileSync(join(here, src), 'utf8'), { loader: 'ts', format: 'esm' }).code))
  return import(file)
}

const { statusToView, serverHeading, canTest, keyHome } = await load(
  '../src/components/ConnectProvider/server/endpointState.ts',
  'endpointState.mjs',
)

// ── statusToView: the GET's answer → the view ────────────────────────────────

test('a failed read is load_error, never an empty connect form', () => {
  assert.deepEqual(statusToView(null), { kind: 'load_error' })
})

test('a read saying nothing is connected is disconnected, which is a different thing', () => {
  assert.deepEqual(
    statusToView({ connected: false, host: '', models: [], embedding_models: [], token_set: false }),
    { kind: 'disconnected' })
})

test('a connected read carries the host, the models, which of them only embed, whether the server can tool, and whether a key is stored', () => {
  assert.deepEqual(
    statusToView({
      connected: true,
      host: 'https://gpu-01.acme.internal:8000',
      models: ['qwen3.5-9b', 'glm-4.7-flash', 'nomic-embed-text:latest'],
      embedding_models: ['nomic-embed-text:latest'],
      tool_support: 'tools',
      token_set: true,
    }),
    {
      kind: 'connected',
      host: 'https://gpu-01.acme.internal:8000',
      models: ['qwen3.5-9b', 'glm-4.7-flash', 'nomic-embed-text:latest'],
      embeddingModels: ['nomic-embed-text:latest'],
      toolSupport: 'tools',
      tokenSet: true,
    })
})

test('a server that classified nothing carries an empty annotation, not a missing one', () => {
  // vLLM, llama.cpp and LiteLLM answer no capability route. The list surface reads this on
  // every row, so absent would be a crash and a guess would grey out a working model.
  const view = statusToView({
    connected: true, host: 'http://box:8000', models: ['llama-3.3-70b'],
    embedding_models: [], token_set: false,
  })
  assert.deepEqual(view.embeddingModels, [])
})

test('a keyless server is connected — token_set is its own axis, not a half-finished setup', () => {
  const view = statusToView({
    connected: true, host: 'http://localhost:11434', models: ['llama3'],
    embedding_models: [], token_set: false,
  })
  assert.equal(view.kind, 'connected')
  assert.equal(view.tokenSet, false)
})

// ── serverHeading ───────────────────────────────────────────────────────────

test('the heading is the host the user will recognise', () => {
  assert.equal(serverHeading('https://gpu-01.acme.internal:8000'), 'https://gpu-01.acme.internal:8000')
})

test('an unparsable host falls back rather than rendering an empty heading', () => {
  assert.equal(serverHeading(''), 'Your server')
  assert.equal(serverHeading('   '), 'Your server')
})

// ── canTest ─────────────────────────────────────────────────────────────────

test('Test needs a URL', () => {
  assert.equal(canTest(''), false)
  assert.equal(canTest('   '), false)
})

test('Test does NOT judge the URL — the guard on the server owns that rule', () => {
  for (const url of [
    'http://localhost:11434',
    'https://gpu-01.acme.internal:8000',
    'box:8000',
    'not a url at all',
  ]) assert.equal(canTest(url), true, url)
})

test('the view carries the answer through as the server spelled it', () => {
  // Carried as the STRING, not reduced to a boolean on the way in: three states cannot ride
  // in two, and the state that would be lost is the one that must not warn.
  for (const tool_support of ['tools', 'no-tools', 'unknown', '']) {
    const view = statusToView({
      connected: true, host: 'http://box:11434', models: ['m'],
      embedding_models: [], tool_support, token_set: false,
    })
    assert.equal(view.kind === 'connected' && view.toolSupport, tool_support)
  }
})


// The server form's key note names where the key lives, by scope — never "this project" for a
// workspace's key.
test('the key note says where the key is kept: the project, just me, or the team', () => {
  assert.equal(keyHome(7, true), 'for this project')
  assert.equal(keyHome(7, false), 'for this project')
  assert.equal(keyHome({ workspaceId: 3 }, true), 'on this computer, for your work here')
  assert.equal(keyHome({ workspaceId: 3 }, false), 'on the Varic server for the team')
})
