// The sentences that tell a user which of their two credentials to destroy.
//
// A wrong one reads perfectly and names the wrong record as the one that acts. The user
// then deletes the secret that was working, and it is unrecoverable — they pasted it months
// ago and have no copy. Nothing is hardcoded per vendor.
//
// The generated `was_effective` history the card used to open with was cut on
// 2026-09-07, and its five cases went with it.
//
// A REACT-FREE LEAF with type-only imports, so esbuild strips the types and node runs the
// real functions. Nothing here is a source assertion.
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
const outDir = mkdtempSync(join(tmpdir(), 'conflict-copy-test-'))

async function load(rel, name) {
  const file = join(outDir, name)
  writeFileSync(file, transformSync(read(rel), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const C = await load('../src/pages/DevToolsPage/IntegrationsTab/conflictCopy.ts', 'conflictCopy.mjs')

test('which one acts NOW is stated, not implied', () => {
  assert.equal(C.nowSentence('GitHub'), 'Right now GitHub is the one that acts.')
})

test('each row carries the VENDOR’s own verdict, per row and not per project', () => {
  // The answer the old shadowing banner could never give: it knew there were two rows and
  // nothing about whether either of them worked.
  assert.equal(C.verdictSentence('GitHub', 'valid'), 'GitHub accepts it.')
  assert.equal(C.verdictSentence('GitHub', 'invalid', 'Bad credentials'),
    'GitHub rejected it: Bad credentials.')
  assert.equal(C.verdictSentence('GitHub', 'unchecked'), 'Not checked yet.')
  assert.equal(C.verdictSentence('Anthropic', 'valid'), 'Anthropic accepts it.',
    'the vendor is a parameter — nothing here is per-vendor copy')
})

test('a rejection with no reason still reads as a sentence', () => {
  assert.equal(C.verdictSentence('GitHub', 'invalid', ''), 'GitHub rejected it: no reason given.')
})

test('the two choices name the records, not "this one" and "the other"', () => {
  assert.equal(C.keepLabel('GitHub'), 'Keep GitHub')
  assert.equal(C.useInsteadLabel('GitHub (from Settings)'), 'Use GitHub (from Settings) instead')
})

test('the confirm says what is destroyed and that it cannot come back', () => {
  const out = C.confirmSentence('GitHub (from Settings)', 'GitHub')
  assert.match(out, /GitHub \(from Settings\)/)
  assert.match(out, /GitHub keeps acting/)
  assert.match(out, /paste it again/,
    'the losing secret is unrecoverable — a confirm that does not say so is ceremony')
})

// ── what `acts` does not cover ────────────────────────────────────────────────────

test('a bot-review project is told that neither row acts for reviews', () => {
  // `ConnectionRow.acts` answers "which ROW acts". varic-bot is a shared identity with no
  // row at all, so under `review_identity: 'bot'` the badge is true and misleading at the
  // same time — a surface confidently naming a credential that is not the one being spent,
  // which is a smaller copy of the defect this whole phase deletes.
  const out = C.actsCaveat('github', 'bot')
  assert.match(out, /varic-bot/)
  assert.match(out, /Reviews/)
})

test('the caveat is silent everywhere it does not apply', () => {
  // A caveat on a state it does not describe is noise, and noise is how people learn to
  // skip the one that matters.
  assert.equal(C.actsCaveat('github', 'account'), '')
  assert.equal(C.actsCaveat('github', null), '', 'a project we could not read is not a bot project')
  assert.equal(C.actsCaveat('anthropic', 'bot'), '',
    'review_identity governs GitHub review posting — it says nothing about who pays for tokens')
})
