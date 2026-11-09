// R133: a behind workstream on the owner's own branch still offers Ship.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const file = join(mkdtempSync(join(tmpdir(), 'ship-behind-')), 'streamStatus.mjs')
writeFileSync(file, transformSync(
  readFileSync(join(here, '../src/pages/DevToolsPage/Stream/streamStatus.ts'), 'utf8'),
  { loader: 'ts', format: 'esm' },
).code)
const { shipsWhileBehind } = await import(file)

const done = { user_owned_branch: true, undelivered_count: 0, ticket_count: 1, done_count: 1 }

test('an owner-branch workstream with all tickets done can ship while behind', () => {
  assert.equal(shipsWhileBehind(done), true)
})

test('a varic-minted branch must Sync first', () => {
  assert.equal(shipsWhileBehind({ ...done, user_owned_branch: false }), false)
})

test('unfinished or undelivered work does not offer Ship', () => {
  assert.equal(shipsWhileBehind({ ...done, done_count: 0 }), false)
  assert.equal(shipsWhileBehind({ ...done, undelivered_count: 1 }), false)
  assert.equal(shipsWhileBehind({ ...done, ticket_count: 0, done_count: 0 }), false)
})
