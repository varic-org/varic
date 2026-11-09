// One granted repository → one picker row.
//
// THE LABEL IS THE FILTERED STRING, and that is the claim worth a test. `SearchSelect` filters
// its list through `useListCollection({ itemToString: i => i.label })`, so a row whose label is
// not its `full_name` renders perfectly and quietly stops being findable — the user types
// `storefront`, gets "No repositories match", and concludes the grant is empty. Nothing fails.
//
// Filtering itself is deliberately NOT re-implemented here: it is the design system's, and
// locale-aware (`useFilter` + `contains`), so `feature/ÜBER` matches `uber`. A second filter in
// this repo would be a second answer to the same question — the defect this tree spends most of
// its comments on. What this file pins is the contract that filter depends on.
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
const outDir = mkdtempSync(join(tmpdir(), 'github-repos-test-'))
const file = join(outDir, 'githubRepos.mjs')
writeFileSync(file, transformSync(
  readFileSync(join(here, '../src/utils/githubRepos.ts'), 'utf8'),
  { loader: 'ts', format: 'esm' },
).code)
const R = await import(file)

const REPOS = [
  { full_name: 'octocat/varic', private: true },
  { full_name: 'octocat/blog', private: false },
  { full_name: 'acme-corp/storefront', private: true },
]

test('the LABEL is the full name, because that is the string the combobox filters on', () => {
  const opts = R.repoOptions(REPOS)
  assert.deepEqual(opts.map(o => o.label), ['octocat/varic', 'octocat/blog', 'acme-corp/storefront'])
  for (const o of opts) {
    assert.equal(o.label, o.value,
      'the label drifted from the value — the row is still selectable and no longer findable')
  }
})

test('either half of owner/name finds the repo', () => {
  // What the design system's `contains` will be given. Owner-only matching would hide every
  // repo from someone who typed the name they actually remember.
  const labels = R.repoOptions(REPOS).map(o => o.label)
  const find = q => labels.filter(l => l.toLowerCase().includes(q.toLowerCase()))
  assert.deepEqual(find('storefront'), ['acme-corp/storefront'])
  assert.deepEqual(find('acme'), ['acme-corp/storefront'])
  assert.deepEqual(find('octocat/'), ['octocat/varic', 'octocat/blog'])
  assert.deepEqual(find('nothing-like-this'), [])
})

test('private is carried as DATA, so the badge cannot disagree with the repo', () => {
  const opts = R.repoOptions(REPOS)
  assert.deepEqual(opts.map(o => o.private), [true, false, true])
})

test('a row is the NAME and nothing else — no second line, whatever the wire sends', () => {
  // A repo dropdown shows no description — the name is enough.
  // `description` is off the wire now, but a
  // desktop plane proxying raw JSON from an older cloud would still send it — and a row that
  // silently grew its prose back would look exactly like this test never existed.
  const opts = R.repoOptions([{ full_name: 'o/r', private: false, description: 'a paragraph' }])
  assert.deepEqual(Object.keys(opts[0]).sort(), ['label', 'private', 'value'])
})

test('the grant’s own order survives — nothing is re-sorted', () => {
  // GitHub's installation listing is already ordered; sorting alphabetically here would bury
  // the repo somebody just created under a hundred old ones.
  assert.deepEqual(
    R.repoOptions(REPOS).map(o => o.value),
    REPOS.map(r => r.full_name),
  )
})

test('an empty grant produces an empty list, not a placeholder row', () => {
  assert.deepEqual(R.repoOptions([]), [])
})
