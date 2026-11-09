/**
 * AN EMBEDDING MODEL IS SHOWN, NOT HIDDEN — and it is only ever shown disabled because a
 * server said so.
 *
 * The bug: varic lists whatever `GET /v1/models` returns, and some of that is embedding
 * models — text in, vectors out, no chat template, no instruction tuning. An LM Studio
 * install holding exactly one model, and that model one of those, makes the picker offer
 * a single row that fails.
 *
 * The fix is NOT to hide it. Someone who sees three models in `ollama list` and two in
 * varic learns nothing and reasonably concludes we are broken. The row stays, disabled,
 * with the reason — the same treatment the picker already gives a model whose runtime this
 * surface cannot execute.
 *
 * WHAT THIS FILE GUARDS is the direction of the mistake. Marking one row is one assertion;
 * everything else here asserts that an unmarked row stays selectable, because a model
 * wrongly greyed out has no retry, no button, and a sentence that sounds authoritative.
 * `catalog.ts` is a REACT-FREE LEAF with one type-only import, so esbuild strips the types
 * and node's runner executes the real derivation (the pattern credential_state.test.mjs
 * established). This is not a source assertion.
 *
 *     npm test -w apps/frontend
 */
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
const out = mkdtempSync(join(tmpdir(), 'embedding-rows-test-'))

const SRC = join(here, '../src/components/ModelPicker/catalog.ts')
const { EMBEDDING_ONLY, EMBEDDING_BADGE, EMBEDDING_NOUN, NO_TOOLS, NO_TOOLS_NOTE, isEmbeddingOnly } =
  await loadTs('../src/components/ModelPicker/catalog.ts')

const row = (name, capabilities = []) => ({
  id: `endpoint/${name}`, name, provider: 'endpoint', runtime: 'endpoint', capabilities,
})

// ── the marked row ──────────────────────────────────────────────────────────

test('a row the server classified as embedding cannot be picked', () => {
  assert.equal(isEmbeddingOnly(row('nomic-embed-text:latest', ['embedding'])), true)
})

test('the reason names the thing before the consequence, and carries no jargon', () => {
  // It renders as the row's tooltip AND in the right pane, where the picker appends a full
  // stop — so it must read as a sentence and must not end in one.
  assert.match(EMBEDDING_ONLY, /^Embedding model/)
  assert.doesNotMatch(EMBEDDING_ONLY, /[.]$/)
  for (const jargon of ['vector', 'embeddings API', 'inference', 'tokenize']) {
    assert.ok(!EMBEDDING_ONLY.toLowerCase().includes(jargon.toLowerCase()), jargon)
  }
})

// ── every other row ─────────────────────────────────────────────────────────

test('a chat model the server described is selectable', () => {
  assert.equal(isEmbeddingOnly(row('qwen2.5-coder:7b', ['completion', 'tools'])), false)
  assert.equal(isEmbeddingOnly(row('qwen3:8b', ['completion'])), false)
})

test('a row from a server that said nothing is selectable', () => {
  // vLLM, llama.cpp and LiteLLM answer no capability route. Silence is not evidence.
  assert.equal(isEmbeddingOnly(row('llama-3.3-70b')), false)
})

test('a row from an older orchestrator, with no capabilities field at all, is selectable', () => {
  assert.equal(isEmbeddingOnly({ id: 'x', name: 'x', capabilities: [] }), false)
  assert.equal(isEmbeddingOnly(undefined), false)
})

test('the NAME is never consulted — only what the server said', () => {
  // `embed` in an id is a coincidence. A fine-tune can carry the word and chat perfectly,
  // and a model renamed on someone's own box carries nothing at all.
  assert.equal(isEmbeddingOnly(row('text-embedding-router:7b', ['completion'])), false)
  assert.equal(isEmbeddingOnly(row('embedgemma:300m', [])), false)
  assert.equal(isEmbeddingOnly(row('mymodel:latest', ['embedding'])), true)
})

// ── the two halves agree ────────────────────────────────────────────────────

test('the capability string is spelled the same in the picker and in the overlay', () => {
  // The fact crosses a wire: the row builder writes it, this module reads it. A rename on
  // either side would silently stop disabling anything — the failure mode that has no
  // symptom until someone's chat returns noise.
  // It moved out of `orchestrator/harness_endpoint.py` on 2026-09-15, when the cloud grew
  // the same overlay and both planes started calling one builder. This file follows the
  // DEFINITION rather than the old address: reading the orchestrator shim would still have
  // found the name, bound to a re-export, and matched nothing.
  // Spelled `join(here, '../../../…')` and not off a repo-root constant: that is the shape
  // `test_source_path_refs.py` can see, and a reference it cannot see is one nothing checks.
  const py = readFileSync(join(here, '../../../services/llm_core/catalog/endpoint_rows.py'), 'utf8')
  const m = /^EMBEDDING = '([^']+)'/m.exec(py)
  assert.ok(m, 'endpoint_rows.py: no top-level EMBEDDING assignment')
  assert.equal(isEmbeddingOnly(row('whatever', [m[1]])), true)
})

// ── the same model on two screens ───────────────────────────────────────────
//
// The picker is not the only place these rows appear any more: the Models tab lists the
// connected server's models too, and it must call an embedder the same thing. Two spellings
// of one fact is not a typo — it is a user being told two different stories about why the
// model they can see will not work.

test('the badge label is a LABEL — short, and not a second copy of the sentence', () => {
  assert.ok(EMBEDDING_BADGE.length <= 20, EMBEDDING_BADGE)
  assert.doesNotMatch(EMBEDDING_BADGE, /[.]$/)
  assert.notEqual(EMBEDDING_BADGE, EMBEDDING_ONLY)
})

test('the counted noun is a noun phrase, not the bare word', () => {
  // "1 embedding" counts vectors — the thing the model produces. The facts line counts MODELS.
  assert.ok(EMBEDDING_NOUN.includes('model'), EMBEDDING_NOUN)
  assert.doesNotMatch(EMBEDDING_NOUN, /s$/, 'the caller pluralises; this is the singular')
})

// ── the OTHER fact a server can tell us, pinned the same way ────────────────
//
// A box can serve the whole Messages wire and still not translate a TOOL CALL — Ollama's
// shim hands the model's call back as ordinary text, so a step that offered tools completes
// having read nothing and reports success. That is a property of the SERVER, not of one
// model, so it is one string rather than a per-row capability; what it shares with the
// embedding fact is that it crosses a wire, and a rename on either side would silently stop
// matching anything.

test('the no-tools value is spelled the same in the browser and in the probe that produces it', () => {
  // The DEFINITION, read off disk: `credentials_core/serverprobe.py` is where the question is
  // asked, and this constant is what its answer is compared against on four Python call sites
  // and two screens. Spelled as a literal relative path for `test_source_path_refs.py`'s
  // sake — a reference it cannot see is one nothing checks.
  const py = readFileSync(join(here, '../../../services/credentials_core/serverprobe.py'), 'utf8')
  const m = /^NO_TOOLS = '([^']+)'/m.exec(py)
  assert.ok(m, 'serverprobe.py: no top-level NO_TOOLS assignment')
  assert.equal(NO_TOOLS, m[1])
})

test('the other two answers get no constant, because nothing may branch on them', () => {
  // The direction of the mistake again. `unknown` and an absent value must reach no screen
  // as a warning, so there is deliberately no EXPORT for either — a spelling the UI could
  // compare against is an invitation to branch on it, and the only safe branch is the one.
  // (The prose above the constant names them freely; what must not exist is a value.)
  const src = readFileSync(SRC, 'utf8')
  assert.ok(!/^export const \w*UNKNOWN/m.test(src), 'catalog.ts exports an unknown constant')
  assert.ok(!/^export const \w*TOOLS_OK/m.test(src), 'catalog.ts exports a tools-ok constant')
  // …and `no-tools` is a real value rather than the empty string it must be distinguishable
  // from, which is the whole reason the field is a string and not a boolean.
  assert.notEqual(NO_TOOLS, '')
})

test('the note says what will not work and what fixes it, and names no product but the fix', () => {
  // The copy rule this feature was corrected into three times: lead with what it means for
  // the reader, name no server products, do not explain the protocol. LiteLLM is the one
  // name that earns its place, because it is genuinely the remedy — `serverprobe`'s
  // neighbouring refusal already names it for the same reason.
  assert.ok(NO_TOOLS_NOTE.includes('LiteLLM'), NO_TOOLS_NOTE)
  for (const jargon of ['tool_use', 'content block', 'Ollama', 'stop_reason', 'Anthropic', 'API']) {
    assert.ok(!NO_TOOLS_NOTE.includes(jargon), jargon)
  }
})

test('the Models list imports every spelling rather than writing its own', () => {
  // A source assertion, and it has to be: these are React components, so node's runner cannot
  // execute them the way it executes the leaf above. What is pinned is the one thing drift can
  // break — that the vocabulary has exactly one home.
  //
  // WHAT THIS CANNOT SEE: a re-SPELLING. Replacing the imported `EMBEDDING_BADGE` with the
  // literal 'Embedding only' passes both halves below — it is not the exact string, so the
  // re-typing check misses it, and the import line still names the constant. That case is
  // caught instead by `noUnusedLocals` in tsconfig.json, which fails the build on the
  // now-unused import. The guarantee is real but it is held by a compiler flag, not by this
  // file: weaken the flag and this pin quietly stops covering the case it looks like it covers.
  for (const [file, names] of [
    ['../src/components/ConnectProvider/server/serverParts.tsx', ['EMBEDDING_ONLY', 'EMBEDDING_BADGE']],
    [
      '../src/components/ConnectProvider/server/ConnectedServer.tsx',
      ['EMBEDDING_NOUN', 'NO_TOOLS', 'NO_TOOLS_NOTE'],
    ],
  ]) {
    const tsx = readFileSync(join(here, file), 'utf8')
    const imported = /import\s*\{([^}]*)\}\s*from\s*'[^']*ModelPicker\/catalog'/.exec(tsx)
    assert.ok(imported, `${file} does not import from the picker catalog at all`)
    for (const name of names) {
      assert.ok(imported[1].includes(name), `${file} does not import ${name}`)
    }
  }
  // …and no spelling is re-typed next to the import, which would pass the check above while
  // still drifting the day one of them is edited.
  const sources = ['../src/components/ConnectProvider/server/serverParts.tsx',
    '../src/components/ConnectProvider/server/ConnectedServer.tsx',
    '../src/components/ConnectProvider/server/endpointState.ts']
    .map(f => readFileSync(join(here, f), 'utf8')).join('\n')
  for (const copy of [EMBEDDING_ONLY, EMBEDDING_BADGE, EMBEDDING_NOUN, NO_TOOLS_NOTE]) {
    assert.ok(!sources.includes(copy), `the Models tab re-spells the copy: ${copy}`)
  }
})
