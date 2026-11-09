// The shape-miss notice (E4): why a Plan or Review turn came back with no card.
//
// The answer renders as prose and is fine; only the fence the mode needed is missing. Say
// nothing and a person comparing two models sees cards from one and prose from the other
// and concludes the second is worse — a delivery difference read as a quality one.
//
// Everything decidable without a DOM lives in `ChatTab/shapeMiss.ts` and is pinned here:
// which payloads become a notice at all (the renderer's ONLY gate is `toShapeMiss` being
// non-null, so "an absent one renders nothing" is exactly `toShapeMiss(undefined) ===
// null`), and the words each one produces. The row itself — ShapeMissNotice.tsx — ships
// untested: there is no React runner in this app and the rulebook scopes vitest to
// apps/extension. Same split as credential_live.test.mjs.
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
const out = mkdtempSync(join(tmpdir(), 'shape-miss-test-'))

const load = async (src, name) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(readFileSync(join(here, src), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const { toShapeMiss, shapeMissText } =
  await load('../src/pages/DevToolsPage/ChatTab/shapeMiss.ts', 'shapeMiss.mjs')

const PLAN = { mode: 'plan', reason: 'no_fence', model: 'gpt-5-codex' }

// ── what becomes a notice ────────────────────────────────────────────────────

test('the contract payload survives whole', () => {
  assert.deepEqual(toShapeMiss(PLAN), { mode: 'plan', reason: 'no_fence', model: 'gpt-5-codex' })
})

test('ABSENT renders nothing — the shape every other turn, and every older host, has', () => {
  // The load-bearing case: this key rides only a plan/review turn that missed, so the
  // no-notice path is the common one and must stay silent, not empty-but-present.
  assert.equal(toShapeMiss(undefined), null)
  assert.equal(toShapeMiss(null), null)
  assert.equal(toShapeMiss({}), null)
})

test('a payload that cannot name BOTH the shape and the model renders nothing', () => {
  // A notice reading "…in the shape undefined mode needs" is worse than no notice.
  assert.equal(toShapeMiss({ mode: 'plan', reason: 'no_fence' }), null)
  assert.equal(toShapeMiss({ mode: 'plan', reason: 'no_fence', model: '' }), null)
  assert.equal(toShapeMiss({ mode: 'plan', reason: 'no_fence', model: '  ' }), null)
  assert.equal(toShapeMiss({ mode: 'build', reason: 'no_fence', model: 'gpt-5-codex' }), null)
  assert.equal(toShapeMiss({ mode: 'plan', reason: 'no_fence', model: 42 }), null)
})

test('a missing reason is survivable — the sentence never needed it', () => {
  assert.deepEqual(toShapeMiss({ mode: 'review', model: 'claude-sonnet-4-5' }),
    { mode: 'review', reason: '', model: 'claude-sonnet-4-5' })
})

// ── the words ────────────────────────────────────────────────────────────────

test('the notice NAMES THE MODEL that ran', () => {
  assert.match(shapeMissText(toShapeMiss(PLAN)), /gpt-5-codex/)
})

test('it says which shape was missing, and that the answer still stands', () => {
  const text = shapeMissText(toShapeMiss(PLAN))
  assert.match(text, /shape Plan mode needs/)
  assert.match(text, /no plan card/)
  assert.match(text, /the answer above is it/)
})

test('Review says Review', () => {
  const text = shapeMissText(toShapeMiss({ mode: 'review', reason: 'no_fence', model: 'gpt-5.1' }))
  assert.match(text, /shape Review mode needs/)
  assert.match(text, /no review card/)
  assert.match(text, /gpt-5\.1/)
})

test('it does not blame the model, and does not read as an error', () => {
  // The whole point: nothing failed. Wording that says otherwise turns a delivery
  // difference back into the quality judgement this notice exists to prevent.
  for (const miss of [PLAN, { mode: 'review', reason: 'no_fence', model: 'gpt-5.1' }]) {
    const text = shapeMissText(toShapeMiss(miss))
    assert.doesNotMatch(text, /fail|error|wrong|invalid|couldn|unable|bad/i)
  }
})

test('the server\'s machine-ish reason is carried, never shown as the sentence', () => {
  // It rides as the row's title (ShapeMissNotice) — findable, not shouted at a reader
  // who would have to parse 'no_fence'.
  assert.doesNotMatch(shapeMissText(toShapeMiss(PLAN)), /no_fence/)
})

test('the notice survives a reload: a stored row maps through the same narrower', () => {
  // The done frame is gone after a reload; the row's `shape_miss` is what keeps the notice.
  const src = readFileSync(join(here, '../src/pages/DevToolsPage/ChatTab/messages.ts'), 'utf8')
  assert.match(src, /const shapeMiss = m\.role === 'assistant' \? toShapeMiss\(m\.shape_miss\) : null/)
  assert.match(src, /\.\.\.\(shapeMiss \? \{ shapeMiss \} : \{\}\)/)
  // and the branch a reloaded message renders through draws it, not only the live one.
  const transcript = readFileSync(join(here, '../src/pages/DevToolsPage/ChatTab/transcript.tsx'), 'utf8')
  assert.equal(transcript.match(/\{msg\.shapeMiss && <ShapeMissNotice miss=\{msg\.shapeMiss\} \/>\}/g).length, 2)
})
