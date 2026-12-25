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
// Whether this person may use a row is read through one util, and what a limited row says
// comes from the builder's own leaf: both compiled here and pointed at.
const compiled = (src, name, edit = (s) => s) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(edit(readFileSync(join(here, src), 'utf8')), { loader: 'ts', format: 'esm' }).code)
  return file
}
const HOST = compiled('../src/utils/runnerStatus.ts', 'runnerStatus.mjs')
const ACCESS = compiled('../src/utils/connectionAccess.ts', 'connectionAccess.mjs', s => s.replace("'./runnerStatus'", `'${HOST}'`))
const LIMITED = compiled(`${TAB}/limited.ts`, 'limited.mjs', s => s.replace("'../../../utils/connectionAccess'", `'${ACCESS}'`))
const { pickableDatabases, closedPick, dbOptionLabel, closedOptionLabel, closedDbHelp, heldHelp, closedOf, withoutClosed, heldStepHelp } = await import(LIMITED)
const { sourcesModeFrom, applySourcesMode, sourceRows, countMeta, SOURCES_SELECTED, USE_PROJECT_SOURCES } =
  await load(`${TAB}/sourcesMode.ts`, 'sourcesMode.mjs', s => s
    .replace("'../../../utils/isSource'", `'${IS_SOURCE}'`)
    .replace("'../../../utils/connectionAccess'", `'${ACCESS}'`)
    .replace("'./limited'", `'${LIMITED}'`))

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

// ── connections limited to chosen people ─────────────────────────────────────

const closedConn = (over) => conn({ public_config: { preset: 'notion' }, kind: 'source', access: 'restricted', can_use: false, ...over })

test('a limited source this person can use is offered, and says who can use it', () => {
  const [row] = sourceRows([conn({ id: 4, name: 'jira', access: 'restricted', can_use: true })], [])
  assert.equal(row.line2, `${row.host} · Chosen people only`)
  assert.equal(row.closed, false)
  // A reason it will not be reached still wins the line.
  const [off] = sourceRows([conn({ id: 4, access: 'restricted', can_use: true, enabled: false })], [])
  assert.match(off.line2, /Turned off in Integrations/)
})

test('one limited to other people is kept, by name, when the step already ticks it', () => {
  const rows = sourceRows([conn({ id: 2, name: 'logs' }), closedConn({ id: 7, name: 'notion' })], [7])
  assert.deepEqual(rows.map(r => [r.name, r.closed, r.removed]), [['logs', false, false], ['notion', true, false]])
  assert.equal(rows[1].line2, "Limited to chosen people — you can't change it")
  assert.equal(rows[1].tone, 'muted')
})

test('one limited to other people and not ticked is not listed at all', () => {
  assert.deepEqual(sourceRows([conn({ id: 2, name: 'logs' }), closedConn({ id: 7 })], []).map(r => r.name), ['logs'])
  assert.deepEqual(sourceRows([closedConn({ id: 7 })], []), [])
})

test('"N connected" counts only what this person may use; "N of M ticked" is unchanged', () => {
  const rows = sourceRows([conn({ id: 2, name: 'logs' }), closedConn({ id: 7, name: 'notion' })], [7])
  assert.equal(countMeta('all', 'ready', rows, [7]), '1 connected')
  assert.equal(countMeta('selected', 'ready', rows, [7]), '1 of 2 ticked')
})

test('the database select offers what this person may use and names the one a step keeps', () => {
  const db = (over) => conn({ integration: 'database', public_config: { engine: 'postgres' }, kind: 'database', ...over })
  const open = db({ id: 1, name: 'app' })
  const mine = db({ id: 2, name: 'ledger', access: 'restricted', can_use: true })
  const theirs = db({ id: 3, name: 'payroll', access: 'restricted', can_use: false })
  const all = [open, mine, theirs, conn({ id: 4, name: 'logs' })]
  assert.deepEqual(pickableDatabases(all).map(c => c.name), ['app', 'ledger'])
  assert.deepEqual([open, mine].map(dbOptionLabel), ['app', 'ledger · chosen people only'])
  assert.equal(closedPick(all, '3'), theirs)
  assert.equal(closedPick(all, '2'), null)
  assert.equal(closedPick(all, ''), null)
  assert.equal(closedOptionLabel(theirs), 'payroll — limited to chosen people')
  assert.equal(closedDbHelp(theirs),
    'payroll is limited to chosen people and you are not one of them. This step keeps it.')
  assert.equal(heldHelp(['Jira']), 'Jira is limited to chosen people and you are not one of them. This step keeps it.')
  assert.equal(heldHelp(['Jira', 'Docs']), 'Jira, Docs are limited to chosen people and you are not one of them. This step keeps them.')
})

test('a step that names a connection its editor may not use is known by it', () => {
  const mine = { id: 2, name: 'Docs', integration: 'mcp', public_config: {}, can_use: true }
  const src = { id: 3, name: 'Jira', integration: 'mcp', public_config: {}, can_use: false }
  const db = { id: 4, name: 'payroll', integration: 'database', public_config: {}, can_use: false }
  const all = [mine, src, db]
  assert.deepEqual(closedOf(all, { sources_selected: '[2, 3]' }), [src])
  assert.deepEqual(closedOf(all, { sources_selected: '["3"]', connection: '4' }), [src, db])
  assert.deepEqual(closedOf(all, { connection: '2', sources_selected: '[2]' }), [])
  assert.deepEqual(closedOf(all, { sources_selected: 'not json' }), [])
  assert.deepEqual(closedOf(all, undefined), [])
  assert.equal(heldStepHelp(['Jira']), "Jira is limited to chosen people and you are not one of them. You can't change this step.")
  assert.equal(heldStepHelp(['Jira', 'payroll']), "Jira, payroll are limited to chosen people and you are not one of them. You can't change this step.")
})

test('a copy of a step leaves behind the connections its maker may not use', () => {
  const all = [
    { id: 2, name: 'Docs', integration: 'mcp', public_config: {}, can_use: true },
    { id: 3, name: 'Jira', integration: 'mcp', public_config: {}, can_use: false },
    { id: 4, name: 'payroll', integration: 'database', public_config: {}, can_use: false },
  ]
  const ask = { model: 'm', use_project_sources: 'true', sources_selected: '[2,3]' }
  assert.deepEqual(withoutClosed(all, ask), { model: 'm', use_project_sources: 'true', sources_selected: '[2]' })
  assert.deepEqual(ask.sources_selected, '[2,3]', 'the original is untouched')
  assert.deepEqual(withoutClosed(all, { connection: '4', query: 'select 1' }), { connection: '', query: 'select 1' })
  const open = { connection: '2', sources_selected: '[2]' }
  assert.deepEqual(withoutClosed(all, open), open)
  assert.deepEqual(closedOf(all, withoutClosed(all, { connection: '4', sources_selected: '[3]' })), [])
})
