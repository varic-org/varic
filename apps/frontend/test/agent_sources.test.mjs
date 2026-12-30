// AN AGENT'S SOURCES CARD (R777): one checkbox per connected source, Read only or Read and
// write, and "Include sources connected later". Its rules run for real off the React-free leaf
// (`sourceAccess.ts`); which rows are sources is the backend's, tested there.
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
const TAB = join(here, '../src/pages/DevToolsPage/AgentsLocalTab')
const read = (p) => readFileSync(p, 'utf8')
const out = mkdtempSync(join(tmpdir(), 'agent-sources-'))
const file = join(out, 'sourceAccess.mjs')
writeFileSync(file, transformSync(read(join(TAB, 'sourceAccess.ts')), { loader: 'ts', format: 'esm' }).code)
const S = await import(file)

const ALL = ['1', '2', '3']

test('an existing agent asks every source, Read only, including later ones', () => {
  assert.deepEqual(S.EVERY, { ids: null, change: [] })
  assert.ok(ALL.every(id => S.ticked(S.EVERY, id)))
  assert.ok(ALL.every(id => S.accessOf(S.EVERY, id) === 'read'))
})

test('unticking one turns include-later off and keeps the rest ticked', () => {
  const s = S.tick(S.EVERY, ALL, '2', false)
  assert.deepEqual(s.ids, ['1', '3'])
  const back = S.tick(s, ALL, '2', true)
  assert.deepEqual([...back.ids].sort(), ALL, 'every row is ticked again')
  assert.notEqual(back.ids, null, 're-ticking by hand never turns include-later back on')
})

test('include-later on ticks every source; off keeps exactly the ticked ones', () => {
  const some = { ids: ['1'], change: [] }
  assert.equal(S.includeLater(some, ALL, true).ids, null)
  assert.deepEqual(S.includeLater(S.EVERY, ALL, false).ids, ALL)
})

test('the select round-trips Read only and Read and write', () => {
  assert.deepEqual(S.ACCESS.map(a => a.label), ['Read only', 'Read and write'])
  const w = S.setAccess(S.EVERY, '2', 'change')
  assert.equal(S.accessOf(w, '2'), 'change')
  assert.equal(S.accessOf(w, '1'), 'read')
  assert.equal(S.accessOf(S.setAccess(w, '2', 'read'), '2'), 'read')
  assert.deepEqual(S.setAccess(w, '2', 'change').change, ['2'], 'no duplicate')
})

test('a row that cannot be asked reads the resolver\'s reason and links to it', () => {
  assert.equal(S.problemLine('turned off in Integrations'), 'Turned off in Integrations')
  assert.equal(S.sourcesHref(7), '/devtools?tab=integrations&section=sources&conn=7')
  assert.equal(S.sourcesHref(), '/devtools?tab=integrations&section=sources')
})

test('Read only says only read-only tools run, and what to do when a source marks none', () => {
  assert.match(S.READ_NOTE, /only the tools a source marks as read-only/)
  assert.match(S.READ_NOTE, /marks none needs Read and write/)
})

test('the card never says "MCP"', () => {
  for (const name of ['AgentSources.tsx', 'sourceAccess.ts'])
    assert.ok(!/\bMCP\b/.test(read(join(TAB, name))), `${name} says "MCP"`)
})

test('a source the viewer cannot use keeps its tick through their ticking and "include later" off', () => {
  const all = ['1', '2', '9']
  // Every source, 9 closed to them: unticking 1 keeps 9 ticked.
  assert.deepEqual(S.tick(S.EVERY, all, '1', false).ids, ['2', '9'])
  // Turning "include later" off keeps 9 too.
  assert.deepEqual(S.includeLater(S.EVERY, all, false).ids, all)
  assert.equal(S.ticked({ ids: ['9'], change: [] }, '9'), true)
})

test('"include later" is locked on for a viewer who cannot use every source, never off', () => {
  const rows = [{ no_access: false }, { no_access: true }]
  assert.equal(S.laterLocked(rows, { ids: ['1'], change: [] }), true)
  assert.equal(S.laterLocked(rows, S.EVERY), false)
  assert.equal(S.laterLocked([{ no_access: false }, {}], { ids: [], change: [] }), false)
  assert.equal(S.LATER_LOCKED, 'Only someone who can use every source can turn this on.')
})
