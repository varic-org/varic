// The agent node's Sources field, decided without a DOM: how the stored cfg becomes a
// mode, how a mode becomes the cfg Apply writes, and which connections are source rows
// with which second line. The React half (SourcePicker.tsx) renders what this decides.
//
// Pure-logic tests in the frontend's `node --test test/` convention (see
// bridge_state.test.mjs): esbuild strips the types and node's built-in runner executes.
// The module is a leaf — no value import to stub.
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
const out = mkdtempSync(join(tmpdir(), 'source-picker-test-'))
const TAB = '../src/pages/DevToolsPage/WorkflowsTab'

const load = async (src, name, edit = (s) => s) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(edit(readFileSync(join(here, src), 'utf8')), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

// `sourcesMode` reads the address predicate from the util it shares with Integrations'
// Sources group (connection_groups.test.mjs pins that both do), so the one runtime specifier
// is pointed at that util compiled here.
const IS_SOURCE = join(out, 'isSource.mjs')
writeFileSync(IS_SOURCE, transformSync(readFileSync(join(here, '../src/utils/isSource.ts'), 'utf8'), { loader: 'ts', format: 'esm' }).code)

const { sourceHost } = await import(IS_SOURCE)
const { sourcesModeFrom, applySourcesMode, sourceRows, countMeta, SOURCES_SELECTED, USE_PROJECT_SOURCES } =
  await load(`${TAB}/sourcesMode.ts`, 'sourcesMode.mjs', s => s.replace("'../../../utils/isSource'", `'${IS_SOURCE}'`))

// ── the stored form, both directions ─────────────────────────────────────────

test('the keys are spelled the way both engines read them', () => {
  assert.equal(USE_PROJECT_SOURCES, 'use_project_sources')
  assert.equal(SOURCES_SELECTED, 'sources_selected')
})

test('no switch, or an empty one, opens as off — every legacy node lands here', () => {
  assert.deepEqual(sourcesModeFrom(undefined), { mode: 'off', ids: [] })
  assert.deepEqual(sourcesModeFrom({}), { mode: 'off', ids: [] })
  assert.deepEqual(sourcesModeFrom({ use_project_sources: '' }), { mode: 'off', ids: [] })
  assert.deepEqual(sourcesModeFrom({ use_project_sources: 'false' }), { mode: 'off', ids: [] })
})

test("'true' with no selection opens as every source — every seeded node lands here", () => {
  assert.deepEqual(sourcesModeFrom({ use_project_sources: 'true' }), { mode: 'all', ids: [] })
  assert.deepEqual(sourcesModeFrom({ use_project_sources: 'true', sources_selected: '' }), { mode: 'all', ids: [] })
  assert.deepEqual(sourcesModeFrom({ use_project_sources: 'true', sources_selected: 'not json' }), { mode: 'all', ids: [] })
})

test("'true' with a selection opens as only-these with those ids ticked", () => {
  assert.deepEqual(sourcesModeFrom({ use_project_sources: 'true', sources_selected: '[12,7]' }), { mode: 'selected', ids: [12, 7] })
  // a row seeded with string ids is read the way Skills are — coerced, not dropped
  assert.deepEqual(sourcesModeFrom({ use_project_sources: 'true', sources_selected: '["12"]' }), { mode: 'selected', ids: [12] })
})

test("a stored empty list is only-these with nothing ticked — the engine offers nothing, and the form must not say 'every'", () => {
  assert.deepEqual(sourcesModeFrom({ use_project_sources: 'true', sources_selected: '[]' }), { mode: 'selected', ids: [] })
})

test('ids are read the way the engine reads them — malformed items dropped, duplicates folded', () => {
  const ids = (raw) => sourcesModeFrom({ use_project_sources: 'true', sources_selected: raw }).ids
  assert.deepEqual(ids('[true]'), [], 'a bool is not an id (the engine drops it; parseIds made it 1)')
  assert.deepEqual(ids('["", " 7 "]'), [7], 'blanks dropped, strings trimmed')
  assert.deepEqual(ids('[null]'), [])
  assert.deepEqual(ids('[1.5]'), [], 'not an integer')
  assert.deepEqual(ids('[-1]'), [], 'no negative id exists')
  assert.deepEqual(ids('[7,7]'), [7], 'a duplicate would count twice in "n of m ticked"')
  assert.deepEqual(ids('[1e400]'), [], 'JSON.parse reads it as Infinity')
  assert.deepEqual(ids('[12, "3"]'), [12, 3], 'order kept')
})

test('a selection the switch is off for keeps its ids so flipping back on shows them', () => {
  assert.deepEqual(sourcesModeFrom({ use_project_sources: '', sources_selected: '[3]' }), { mode: 'off', ids: [3] })
})

test('apply: off writes an empty switch and DELETES the selection key', () => {
  const cfg = { kind: 'agent', use_project_sources: 'true', sources_selected: '[12]' }
  applySourcesMode(cfg, 'off', [12])
  assert.deepEqual(cfg, { kind: 'agent', use_project_sources: '' })
})

test('apply: all writes the on-bit exactly as today and DELETES the selection key', () => {
  const cfg = { use_project_sources: '', sources_selected: '[12]' }
  applySourcesMode(cfg, 'all', [12])
  assert.deepEqual(cfg, { use_project_sources: 'true' })
  assert.ok(!('sources_selected' in cfg), 'a present-and-empty key would byte-mismatch every seeded node')
})

test('apply: selected writes the on-bit plus the ids as a JSON array of numbers', () => {
  const cfg = {}
  applySourcesMode(cfg, 'selected', [12, 7])
  assert.deepEqual(cfg, { use_project_sources: 'true', sources_selected: '[12,7]' })
})

// ── the count beside the label ────────────────────────────────────────────────

test('the count meta says nothing until the connections have actually arrived', () => {
  const rows = sourceRows([conn({})], [])
  for (const status of ['loading', 'failed']) {
    for (const mode of ['off', 'all', 'selected']) {
      assert.equal(countMeta(mode, status, rows, []), '', `${mode}/${status}`)
      assert.equal(countMeta(mode, status, [], []), '', `${mode}/${status} with no rows`)
    }
  }
})

test('once ready: nothing in off, "n connected" in all, "t of n ticked" in only-these', () => {
  const two = sourceRows([conn({ id: 1, name: 'a' }), conn({ id: 2, name: 'b' })], [1])
  assert.equal(countMeta('off', 'ready', two, [1]), '')
  assert.equal(countMeta('all', 'ready', two, [1]), '2 connected')
  assert.equal(countMeta('all', 'ready', [], []), 'none connected')
  assert.equal(countMeta('selected', 'ready', two, [1]), '1 of 2 ticked')
  // a removed id is a row too — it is ticked and listed, so it counts on both sides
  assert.equal(countMeta('selected', 'ready', sourceRows([conn({ id: 1, name: 'a' })], [1, 9]), [1, 9]), '2 of 2 ticked')
  assert.equal(countMeta('all', 'ready', sourceRows([conn({ id: 1, name: 'a' })], [1, 9]), [1, 9]), '1 connected')
})

// ── which connections are rows, and what their second line says ───────────────

const conn = (over) => ({
  id: 1, integration: 'http', name: 'logs', public_config: { url: 'https://logs.example:8443/mcp' },
  secret_keys: [], acts: true, state: 'valid', can_check: false, enabled: true, ...over,
})

test('sourceHost keeps the port and falls back to the raw address when it will not parse', () => {
  assert.equal(sourceHost(conn({})), 'logs.example:8443')
  assert.equal(sourceHost(conn({ public_config: { url: 'not a url' } })), 'not a url')
})

test('a server Varic runs (MongoDB) is a row with no address: its line is the hosts it reaches', () => {
  const mongo = conn({
    id: 4, integration: 'mongodb', name: 'orders',
    public_config: { hosted: 'mongodb', read_only: true, hosts: 'db.example:27017' },
  })
  const forged = conn({ id: 5, integration: 'database', name: 'pg', public_config: { hosted: 'mongodb', host: 'x' } })
  const rows = sourceRows([mongo, forged], [])
  assert.deepEqual(rows.map(r => [r.id, r.host, r.line2]), [[4, 'db.example:27017', 'db.example:27017']])
})

test('only url-bearing connections are rows — a github or slack row without an address never appears', () => {
  const rows = sourceRows([
    conn({ id: 1, name: 'logs' }),
    conn({ id: 2, integration: 'github', name: 'GitHub', public_config: { repo: 'o/r' } }),
    conn({ id: 3, integration: 'slack', name: 'acme', public_config: { team_id: 'T1' } }),
    conn({ id: 4, name: 'blank', public_config: { url: '   ' } }),
  ], [])
  assert.deepEqual(rows.map(r => r.id), [1])
})

test('rows sort by name, and ticked ids with no row come last as removed', () => {
  const rows = sourceRows([conn({ id: 5, name: 'sentry' }), conn({ id: 2, name: 'logs' })], [9, 5])
  assert.deepEqual(rows.map(r => [r.id, r.name, r.removed]), [[2, 'logs', false], [5, 'sentry', false], [9, 'Source #9', true]])
  assert.equal(rows[2].line2, 'Removed from Integrations — untick to drop it')
  assert.equal(rows[2].tone, 'warn')
})

test('a healthy row says its host, in the muted tone', () => {
  const [row] = sourceRows([conn({})], [])
  assert.deepEqual([row.line2, row.tone, row.off], ['logs.example:8443', 'muted', false])
  for (const state of ['unchecked', 'stored', 'valid']) {
    assert.equal(sourceRows([conn({ state })], [])[0].line2, 'logs.example:8443', state)
  }
})

test('turned off in Integrations wins over the state and dims the row', () => {
  const [row] = sourceRows([conn({ enabled: false, state: 'invalid' })], [])
  assert.deepEqual([row.line2, row.tone, row.off], ["Turned off in Integrations — won't be reached", 'muted', true])
})

test('rejected and expired rows say so in the warn tone', () => {
  assert.deepEqual(
    [sourceRows([conn({ state: 'invalid' })], [])[0].line2, sourceRows([conn({ state: 'invalid' })], [])[0].tone],
    ["Rejected in Integrations — won't be reached", 'warn'])
  assert.deepEqual(
    [sourceRows([conn({ state: 'expired' })], [])[0].line2, sourceRows([conn({ state: 'expired' })], [])[0].tone],
    ["Grant expired — won't be reached", 'warn'])
})

test('a renamed source is simply its new name — the id is what is stored', () => {
  const [row] = sourceRows([conn({ id: 12, name: 'sentry (prod)' })], [12])
  assert.deepEqual([row.id, row.name, row.removed], [12, 'sentry (prod)', false])
})
