// "Something else (tell me)" answered in the page composer (real e2e, 2026-10-03): picking it,
// typing in the composer, then pressing the block's Send answers sent only the option's label,
// and the agent asked again. Enter in the composer delivered it. Both paths now send the text.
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
const require = createRequire(import.meta.url)
const { transformSync } = require('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'setup-other-'))
const TAB = join(here, '../src/pages/DevToolsPage/HowToRunTab')
const CHAT = join(here, '../src/pages/DevToolsPage/ChatTab')
const ts = (dir, f) => transformSync(readFileSync(join(dir, f), 'utf8'), { loader: 'ts', format: 'esm' }).code

const LEAVES = ['setupThread', 'setupAsks', 'setupCopy', 'unwatchedCopy', 'setupConversation']
for (const m of LEAVES) {
  writeFileSync(join(outDir, `${m}.mjs`), ts(TAB, `${m}.ts`)
    .replace(new RegExp(`(['"])\\./(${LEAVES.join('|')})\\1`, 'g'), "'./$2.mjs'"))
}
writeFileSync(join(outDir, 'questionChoices.mjs'), ts(CHAT, 'questionChoices.ts'))

const T = await import(join(outDir, 'setupThread.mjs'))
const V = await import(join(outDir, 'setupConversation.mjs'))
const Q = await import(join(outDir, 'questionChoices.mjs'))

const ASK = { id: 'ask-9', kind: 'question', question: 'Which database?', options: ['Postgres', 'SQLite', 'Something else (tell me)'] }
const thread = T.applyFrame({ ...T.emptyThread(), phase: 'running' }, { kind: 'event', event: 'needs_you', ask: ASK })
const qs = V.pendingQuestions(thread, null, true)
const optionId = label => qs[0].options.find(o => o.label === label).id

test('"Something else" + a composer draft sends the draft, not the label', () => {
  const choices = { 'ask-9': { kind: 'option', id: optionId('Something else (tell me)') } }
  const eff = Q.withComposerDraft(qs, choices, '  MySQL 8 on port 3307 ')
  assert.equal(Q.readyToSend(qs, eff), true)
  assert.deepEqual(V.answerPlan(thread, qs, Q.compose(qs, eff)).answers, [{ id: 'ask-9', value: 'MySQL 8 on port 3307' }])
})

test('a normal option is untouched by whatever the composer holds', () => {
  const choices = { 'ask-9': { kind: 'option', id: optionId('SQLite') } }
  const eff = Q.withComposerDraft(qs, choices, 'half-typed note')
  assert.equal(eff, choices, 'same object: the draft was not used, so the composer keeps it')
  assert.deepEqual(V.answerPlan(thread, qs, Q.compose(qs, eff)).answers, [{ id: 'ask-9', value: 'SQLite' }])
})

test('"Something else" with an empty composer is not sendable', () => {
  const choices = { 'ask-9': { kind: 'option', id: optionId('Something else (tell me)') } }
  assert.equal(Q.readyToSend(qs, Q.withComposerDraft(qs, choices, '   ')), false)
})

test('only a bare "other" option is one: an option that merely starts with the word is not', () => {
  for (const l of ['Something else (tell me)', 'Something else…', 'Other', 'other:', 'Something else']) assert.ok(Q.isOtherOption(l), l)
  for (const l of ['Other database (MySQL)', 'Otherwise skip it', 'Something else entirely is running on 3000']) assert.ok(!Q.isOtherOption(l), l)
})

// Two questions both on "Something else" got the ONE composer draft as both answers (review,
// 2026-10-03). The composer answers only when exactly one question picked it; otherwise each
// question gets its own inline field.
const OTHER2 = { id: 'q2', options: [{ id: 'o1', label: 'Yes' }, { id: 'o2', label: 'Other' }] }
const qs2 = [...qs, OTHER2]

test('composerOther: exactly one "other" pick takes the composer; two or none do not', () => {
  const one = { 'ask-9': { kind: 'option', id: optionId('Something else (tell me)') }, q2: { kind: 'option', id: 'o1' } }
  const two = { ...one, q2: { kind: 'option', id: 'o2' } }
  assert.equal(Q.composerOther(qs2, one), 'ask-9')
  assert.equal(Q.composerOther(qs2, two), null)
  assert.equal(Q.composerOther(qs2, { q2: { kind: 'option', id: 'o1' } }), null)
})

test('two "other" picks never share the draft: each answers with its own field', () => {
  const two = { 'ask-9': { kind: 'option', id: optionId('Something else (tell me)') }, q2: { kind: 'option', id: 'o2' } }
  assert.equal(Q.readyToSend(qs2, Q.withComposerDraft(qs2, two, 'MySQL')), false, 'the draft answers neither')
  const eff = Q.withComposerDraft(qs2, two, 'MySQL', { 'ask-9': 'MariaDB', q2: 'Maybe' })
  assert.deepEqual(Q.compose(qs2, eff), [{ id: 'ask-9', other: 'MariaDB' }, { id: 'q2', other: 'Maybe' }])
})
