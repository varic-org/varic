// What a repository row says in the picker, and what the search finds.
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
const file = join(mkdtempSync(join(tmpdir(), 'repo-rows-')), 'repoRows.mjs')
writeFileSync(file, transformSync(readFileSync(join(here, '../src/utils/repoRows.ts'), 'utf8'), { loader: 'ts', format: 'esm' }).code)
const { repoRows } = await import(file)

const repo = (full_name, extra = {}) => ({ full_name, private: false, push: true, used_by: [], problem: '', ...extra })
const REPOS = [
  repo('octocat/varic', { private: true }),
  repo('octocat/blog', { used_by: ['Website'] }),
  repo('acme-corp/storefront', { used_by: ['Todo app', 'Shop'] }),
]

test('keeps the order the host served (most recently pushed first)', () => {
  assert.deepEqual(repoRows(REPOS, '').map(r => r.value), ['octocat/varic', 'octocat/blog', 'acme-corp/storefront'])
})

test('search matches either half of the full name, case-insensitively', () => {
  assert.deepEqual(repoRows(REPOS, 'STORE').map(r => r.value), ['acme-corp/storefront'])
  assert.deepEqual(repoRows(REPOS, 'octocat').map(r => r.value), ['octocat/varic', 'octocat/blog'])
  assert.deepEqual(repoRows(REPOS, 'nothing'), [])
})

test('names the projects using a repository, never the one picking', () => {
  assert.equal(repoRows(REPOS, 'blog')[0].note, 'Used by Website')
  assert.equal(repoRows(REPOS, 'store', 'Todo app')[0].note, 'Used by Shop')
  assert.equal(repoRows(REPOS, 'blog', 'Website')[0].note, '')
  assert.equal(repoRows(REPOS, 'varic')[0].note, 'Private')
})
