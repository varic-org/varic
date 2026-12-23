// A workspace is personal (the desktop app's own page) or a team's (a Varic server's page):
// never both on one page.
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
const file = join(mkdtempSync(join(tmpdir(), 'team-rows-')), 'teamRows.mjs')
writeFileSync(file, transformSync(readFileSync(join(here, '../src/utils/teamRows.ts'), 'utf8'), { loader: 'ts', format: 'esm' }).code)
const T = await import(file)

test('the app page is a personal workspace; a server\'s page, in the app or not, a team\'s', () => {
  assert.deepEqual(T.groupsFor('app'), { mine: true })
  assert.deepEqual(T.groupsFor('cloudWindow'), { mine: false })
  assert.deepEqual(T.groupsFor('web'), { mine: false })
})

test('the hosted page reads what it was asked to open', () => {
  assert.equal(T.hostedAsk('?tab=agents&new=team').newTeam, true)
  assert.equal(T.hostedAsk('?tab=agents&agent=12').agent, 12)
  assert.equal(T.hostedAsk('?tab=agents&agent=x').agent, null)
  assert.equal(T.hostedAsk('?tab=agents&agent=12&turn=40').turn, 40)
  assert.equal(T.hostedAsk('?tab=agents&agent=12&turn=x').turn, null)
  assert.equal(T.hostedAsk('?tab=agents&turn=40').turn, null)
  assert.deepEqual(T.hostedAsk('?tab=settings&section=providers&add=team'), { newTeam: false, agent: null, turn: null, template: null })
  assert.deepEqual(T.hostedAsk(''), { newTeam: false, agent: null, turn: null, template: null })
  assert.equal(T.hostedAsk('?tab=agents&new=team&template=pr-reviewer').template, 'pr-reviewer')
  assert.equal(T.hostedAsk('?tab=agents&template=pr-reviewer').template, null)
})
