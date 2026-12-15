// A workstream's issue in the room (Room/issueState.ts): nothing when it has none; the key, a
// link only when the workspace has a pattern, and the linked-later note when the key is not
// in the branch. Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'issue-state-test-'))
const file = join(out, 'issueState.mjs')
writeFileSync(file, transformSync(
  readFileSync(join(here, '../src/pages/DevToolsPage/Room/issueState.ts'), 'utf8'),
  { loader: 'ts', format: 'esm' },
).code)
const { issueView, LINKED_LATER } = await import(file)

test('a workstream with no issue shows nothing', () => {
  assert.equal(issueView(null), null)
  assert.equal(issueView(undefined), null)
  assert.equal(issueView({ key: '', url: '', title: '', in_branch: false }), null)
})

test('a key given at creation is in the branch: chip, no note', () => {
  const v = issueView({ key: 'UF-1394', url: 'https://acme.atlassian.net/browse/UF-1394', title: '', in_branch: true })
  assert.equal(v.key, 'UF-1394')
  assert.equal(v.href, 'https://acme.atlassian.net/browse/UF-1394')
  assert.equal(v.label, 'Ticket UF-1394')
  assert.equal(v.note, null)
})

test('a key linked later says the branch keeps its name', () => {
  const v = issueView({ key: 'UF-7', url: '', title: 'Login', in_branch: false })
  assert.equal(v.href, '')
  assert.equal(v.label, 'Ticket UF-7: Login')
  assert.equal(v.note, `Linked UF-7. ${LINKED_LATER}`)
})
