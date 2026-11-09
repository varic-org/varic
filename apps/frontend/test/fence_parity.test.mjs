/**
 * The TYPESCRIPT half of the cross-language fence pin. Its twin is
 * `services/orchestrator/tests/test_fence_parity.py`, and both assert against ONE corpus:
 * `services/plans_core/fence_corpus.json`.
 *
 * The fence protocol is implemented twice — Python for the server ("this turn produced a
 * plan") and here for the client ("render a card", "hide the fence"). Both read the SAME
 * assistant-message bytes, so a disagreement means the two ends believe different things
 * about one message. Two user-visible bugs on this branch came from exactly that: the ghost
 * card and the raw JSON in the transcript. Neither side's own suite could see them, because
 * each fed its own parser its own inputs.
 *
 * Building the corpus found EIGHT disagreements on first run. They are fixed; this file is
 * what stops them coming back. When the protocol changes: add the case to the corpus first,
 * watch BOTH suites go red, then change both parsers.
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import family from '../test-support/chat_family.mjs'

const here = dirname(fileURLToPath(import.meta.url))
// THE WHOLE ChatTab DIRECTORY, not helpers.ts alone. This half of the parity pin has to
// hold the CLIENT's parser against the corpus; a read narrowed to one file would keep
// passing after a split moved that parser into a sibling, and the claim would quietly
// stop being checked while both suites stayed green.
const { decodePlanFence, stripPlanFence } = family

const corpus = JSON.parse(
  readFileSync(join(here, '../../../services/plans_core/fence_corpus.json'), 'utf8'))

test('the corpus is reachable and not empty', () => {
  // Guard the guard: an unreadable corpus would make every case below pass vacuously.
  assert.ok(corpus.cases.length >= 10, `only ${corpus.cases.length} cases loaded`)
})

for (const c of corpus.cases) {
  test(`decodes: ${c.name}`, () => {
    const got = decodePlanFence(c.input)
    assert.equal(got !== null, c.decodes, `${c.name} — ${c.why}`)
    if (c.decodes) {
      assert.equal(got.title, c.title)
      // KEY PRESENCE, not truthiness — the Python half gates on `in`, and a future case
      // pinning `cited_files: []` would otherwise be asserted on the server and silently
      // skipped here: a parity harness that has itself drifted.
      if ('cited_files' in c) assert.deepEqual(got.citedFiles, c.cited_files)
    }
  })

  test(`body: ${c.name}`, () => {
    // The half that drifted: what the USER reads once the metadata block is removed. The
    // server must produce the identical string for the same bytes.
    assert.equal(stripPlanFence(c.input), c.body, `${c.name} — ${c.why}`)
  })
}
