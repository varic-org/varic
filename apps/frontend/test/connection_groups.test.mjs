// Which group a connected row sits under — Used by varic / Sources / Databases — and the one
// property that makes the middle group honest: it is EXACTLY the node's Sources list.
//
// The grouping is invisible when it is wrong. A by-address row filed under Databases still
// renders a perfectly good row; nothing fails, nothing logs. And the Sources group and the
// agent node's picker are two screens reading one predicate — the day one of them grows a
// private copy, they drift apart silently and a source ticked on the node is missing from
// the page that says where sources live. So both are executed here, react-free, and the
// shared predicate is pinned at the module boundary: both modules must IMPORT `isSource`
// from `utils/isSource` at runtime (esbuild strips a type-only import, so a stale one would
// not count).
//
// Pure-logic tests in the frontend's `node --test test/` convention (see
// source_picker.test.mjs): esbuild strips the types and node's built-in runner executes.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
import { compileDir } from '../test-support/ts_dir.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const read = (rel) => readFileSync(join(here, rel), 'utf8')
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'connection-groups-test-'))

// THE DIRECTORY, not one file — the catalog is a barrel and the next split must stay
// invisible here (browse_catalog.test.mjs says why).
const CATALOG_DIR = join(here, '../src/pages/DevToolsPage/IntegrationsTab/catalog')
const CATALOG = join(compileDir(CATALOG_DIR), 'index.mjs')

/** Point a runtime specifier at a module compiled here — and REFUSE if the module does not
 *  import it at all. That refusal is the pin: a file that stopped importing the shared
 *  predicate has grown its own, and this is where that shows up. */
function rewire(code, rel, spec, to) {
  const re = new RegExp(`from ['"]${spec.replace(/[./]/g, '\\$&')}['"]`)
  assert.match(code, re, `${rel} does not import ${spec} at runtime — is it using a private copy?`)
  return code.replace(re, `from '${to}'`)
}

async function load(rel, name, edits = []) {
  let code = transformSync(read(rel), { loader: 'ts', format: 'esm' }).code
  for (const [spec, to] of edits) code = rewire(code, rel, spec, to)
  const file = join(out, name)
  writeFileSync(file, code)
  return { mod: await import(file), file }
}

const { file: IS_SOURCE } = await load('../src/utils/isSource.ts', 'isSource.mjs')
// Whether this person may use a row has ONE reader, pinned the same way as the predicate.
const { file: HOST } = await load('../src/utils/runnerStatus.ts', 'runnerStatus.mjs')
const { file: ACCESS } = await load('../src/utils/connectionAccess.ts', 'connectionAccess.mjs', [['./runnerStatus', HOST]])
const { mod: G } = await load('../src/pages/DevToolsPage/IntegrationsTab/groups.ts', 'groups.mjs', [
  ['./catalog', CATALOG],
  ['../../../utils/isSource', IS_SOURCE],
  ['../../../utils/connectionAccess', ACCESS],
])
const { file: LIMITED } = await load('../src/pages/DevToolsPage/WorkflowsTab/limited.ts', 'limited.mjs', [
  ['../../../utils/connectionAccess', ACCESS],
])
const { mod: M } = await load('../src/pages/DevToolsPage/WorkflowsTab/sourcesMode.ts', 'sourcesMode.mjs', [
  ['../../../utils/isSource', IS_SOURCE],
  ['../../../utils/connectionAccess', ACCESS],
  ['./limited', LIMITED],
])
const C = await import(CATALOG)

const row = (over) => ({
  id: 1, integration: 'github', name: 'row', public_config: {}, secret_keys: [],
  acts: true, state: 'valid', can_check: false, enabled: true, ...over,
})

// What the executing plane serves (integrations.catalog.describe().engines). MySQL has no
// card in TypeScript — it is one engine file on the backend (R385) and this list is how
// the page learns of it.
const ENGINES = [
  { id: 'mysql', name: 'MySQL', default_port: 3306 },
  { id: 'postgres', name: 'Postgres', default_port: 5432 },
]

// ── every card says what it is for ────────────────────────────────────────────────

test('every catalog card declares a role, and BY_ADDRESS does too', () => {
  for (const e of [...C.CATALOG, C.BY_ADDRESS]) {
    assert.ok(e.role === 'acts' || e.role === 'reads', `${e.id} has role ${JSON.stringify(e.role)}`)
  }
})

test('the three groups, in the order the page draws them, each with a heading and a line', () => {
  assert.deepEqual(G.GROUP_ORDER, ['varic', 'sources', 'data'])
  assert.deepEqual(G.GROUP_ORDER.map(g => G.GROUP_COPY[g].heading), ['Used by varic', 'Sources', 'Databases'])
  for (const g of G.GROUP_ORDER) assert.ok(G.GROUP_COPY[g].line, g)
})

test('Sources and Databases each have one door and one empty line; Used by varic has neither', () => {
  assert.equal(G.GROUP_COPY.varic.door, '')
  assert.equal(G.GROUP_COPY.varic.empty, '')
  assert.deepEqual([G.GROUP_COPY.sources.door, G.GROUP_COPY.data.door], ['Add MCP server', 'Add database'])
  assert.ok(G.GROUP_COPY.sources.empty && G.GROUP_COPY.data.empty)
})

test('Sources alone has a second way in, Browse connections; the other two have none', () => {
  // The same form behind both: one reached by a pasted address, one through the list of
  // servers the engine's registry serves. Databases keeps its one door (the engine is a
  // select on its form, not a card); Used by varic's doors are its slots.
  assert.equal(G.GROUP_COPY.sources.browse, 'Browse connections')
  assert.equal(G.GROUP_COPY.data.browse, '')
  assert.equal(G.GROUP_COPY.varic.browse, '')
})

test('the word between the door and Browse is copy, not markup, and only Sources has one', () => {
  // THE BUG THIS WOULD HAVE CAUGHT: an "or" typed into the JSX. Every word on that screen
  // comes from this file, and a joiner rendered beside an absent second way in would read
  // "Add database or" with nothing after it.
  assert.equal(G.GROUP_COPY.sources.joiner, 'or')
  assert.equal(G.GROUP_COPY.data.joiner, '')
  assert.equal(G.GROUP_COPY.varic.joiner, '')
  for (const g of G.GROUP_ORDER) {
    const copy = G.GROUP_COPY[g]
    assert.equal(Boolean(copy.joiner), Boolean(copy.browse), `${g}: a joiner needs something to join`)
  }
})

// ── a door renders only where the workspace can use what it adds ──────────────────

test('both kinds of workspace get both doors — the database executor runs on both', () => {
  assert.deepEqual(G.DOORS, { varic: 'none', sources: 'door', data: 'door' })
})

test('no group has a sentence saying its door is on another plane — there is no such plane', () => {
  for (const g of G.GROUP_ORDER) assert.ok(!('elsewhere' in G.GROUP_COPY[g]), g)
})

// ── rule 1: an address makes a source, whatever the card ──────────────────────────

test('a by-address row lands in Sources', () => {
  assert.equal(G.groupOf(row({ integration: 'http', public_config: { url: 'https://logs.example/mcp' } })), 'sources')
})

test('a url-bearing row lands in Sources whatever its card — acts, reads or unknown', () => {
  for (const integration of ['github', 'slack', 'sentry', 'database', 'nobody-has-this']) {
    assert.equal(G.groupOf(row({ integration, public_config: { url: 'https://x.example' } })), 'sources', integration)
  }
})

test('a blank address is no address', () => {
  assert.equal(G.groupOf(row({ integration: 'sentry', public_config: { url: '   ' } })), 'data')
  assert.equal(G.groupOf(row({ integration: 'http', public_config: {} })), 'data')
})

// ── rule 2: the card says what it is for ──────────────────────────────────────────

test('what varic acts with sits under Used by varic', () => {
  for (const integration of ['github', 'anthropic', 'openai', 'gemini', 'slack']) {
    assert.equal(G.groupOf(row({ integration })), 'varic', integration)
  }
})

test('legacy rows — jsijd · MongoDB and sjosj · BigQuery — sit under Databases', () => {
  // Their cards were cut (nothing reads them); the rows still render, under Databases, where
  // ConnectionRow says "Not supported — remove it".
  assert.equal(G.groupOf(row({ id: 7, integration: 'mongo', name: 'jsijd' })), 'data')
  assert.equal(G.groupOf(row({ id: 8, integration: 'bigquery', name: 'sjosj' })), 'data')
})

test('a row for any vendor that was cut sits under Databases, never under Used by varic', () => {
  // Used by varic is a claim; a row nobody can spend must not make it on a guess.
  for (const integration of ['gitlab', 'discord', 'linear', 'aws', 'vercel', 'sentry', 'datadog', 'redis', 's3']) {
    assert.equal(G.groupOf(row({ integration })), 'data', integration)
  }
})

test('a database row finds its card through the engine', () => {
  assert.equal(G.groupOf(row({ integration: 'database', public_config: { engine: 'postgres' } })), 'data')
})

// ── rule 3: nothing claims it ⇒ Databases ──────────────────────────────────────────────

test('a database row is Databases whatever its engine — the served list is never consulted', () => {
  // `groupOf` takes no engines on purpose: a database row with no address has exactly one
  // group, so the answer must not wait on a round trip.
  for (const engine of ['mysql', 'sqlite', 'cockroach', '']) {
    assert.equal(G.groupOf(row({ integration: 'database', public_config: { engine } })), 'data', engine)
  }
  assert.equal(G.groupOf.length, 1, 'groupOf grew a second parameter')
})

test('an integration no card knows, with no address, is Databases', () => {
  assert.equal(G.groupOf(row({ integration: 'nobody-has-this' })), 'data')
})

// ── the Sources group IS the node's list ──────────────────────────────────────────

test("the Sources group is the node picker's list — same order, plus the servers Varic runs", () => {
  const conns = [
    row({ id: 1, integration: 'http', name: 'zeta', public_config: { url: 'https://z.example' } }),
    row({ id: 2, integration: 'github', name: 'GitHub', public_config: { repo: 'o/r' } }),
    row({ id: 3, integration: 'slack', name: 'alpha', public_config: { url: 'https://a.example' } }),
    row({ id: 4, integration: 'mongo', name: 'jsijd' }),
    row({ id: 5, integration: 'http', name: 'blank', public_config: { url: ' ' } }),
    row({ id: 6, integration: 'datadog', name: 'mid', public_config: { url: 'https://m.example' }, enabled: false }),
    row({ id: 7, integration: 'mongodb', name: 'orders', public_config: { hosted: 'mongodb', hosts: 'db:27017' } }),
  ]
  const group = conns.filter(c => G.groupOf(c) === 'sources').sort((a, b) => a.name.localeCompare(b.name)).map(c => c.id)
  const picker = M.sourceRows(conns, []).map(r => r.id)
  assert.deepEqual(group, [3, 6, 1])
  // MongoDB runs as a source but is filed under Databases, where people look for it.
  assert.deepEqual(picker, [3, 6, 7, 1])
  assert.equal(G.groupOf(conns[6]), 'data')
})

test('a MongoDB row is a supported database, and says Read only the way the owner wrote it', () => {
  const mongo = (cfg) => row({ id: 8, integration: 'mongodb', name: 'orders', public_config: { hosted: 'mongodb', ...cfg } })
  assert.equal(G.groupOf(mongo({ read_only: true })), 'data')
  assert.equal(G.isSupported(mongo({ read_only: true }), null), true)
  assert.equal(C.markIdOf('mongodb', { hosted: 'mongodb' }, null), 'mongodb')
  assert.equal(C.typeLabelOf('mongodb', { hosted: 'mongodb', read_only: true }, null), 'MongoDB · Read only')
  assert.equal(C.typeLabelOf('mongodb', { hosted: 'mongodb', read_only: true, no_access_control: true }, null),
    'MongoDB · Read only (server has no sign-in)')
  assert.equal(C.typeLabelOf('mongodb', { hosted: 'mongodb', read_only: false }, null), 'MongoDB')
  // `hosted` naming another integration is not a server Varic runs for this row
  assert.equal(C.typeLabelOf('database', { engine: 'postgres', hosted: 'mongodb' }, null), 'Postgres')
})

// ── what a row can offer: supported, or "Not supported — remove it" ──────────────

test('a url-bearing row is supported whatever it is marked — a preset is not a card', () => {
  // THE BUG THIS WOULD HAVE CAUGHT: a Sentry row saved from Browse carries
  // `public_config.preset = 'sentry'`, so `markIdOf` answers 'sentry' for its logo — and
  // read through the card table alone that is a vendor that was cut, filed as
  // "Not supported — remove it" with only Remove in its menu.
  const url = 'https://mcp.sentry.dev/mcp'
  for (const engines of [ENGINES, null]) {
    assert.equal(G.isSupported(row({ integration: 'http', public_config: { url, preset: 'sentry' } }), engines), true)
    assert.equal(G.isSupported(row({ integration: 'http', public_config: { url } }), engines), true)
    assert.equal(G.isSupported(row({ integration: 'nobody-has-this', public_config: { url } }), engines), true)
  }
})

test('a row no card claims and no address reaches is not supported', () => {
  for (const engines of [ENGINES, null]) {
    assert.equal(G.isSupported(row({ integration: 'datadog' }), engines), false)
    assert.equal(G.isSupported(row({ integration: 'sentry', public_config: { preset: 'sentry' } }), engines), false)
    assert.equal(G.isSupported(row({ integration: 'database' }), engines), false, 'no engine at all')
  }
  // an engine neither a card nor the served list names: today's cut-vendor row
  assert.equal(G.isSupported(row({ integration: 'database', public_config: { engine: 'cockroach' } }), ENGINES), false)
})

test('a card that claims the row keeps it supported', () => {
  for (const integration of ['github', 'slack', 'anthropic']) {
    assert.equal(G.isSupported(row({ integration }), ENGINES), true, integration)
    assert.equal(G.isSupported(row({ integration }), null), true, integration)
  }
  assert.equal(G.isSupported(row({ integration: 'database', public_config: { engine: 'postgres' } }), ENGINES), true)
  assert.equal(G.isSupported(row({ integration: 'database', public_config: { engine: 'postgres' } }), null), true)
})

test('an engine the plane SERVES keeps its row supported, card or no card', () => {
  // THE DEFECT THIS PINS (architect, 2026-09-18): a MySQL row read "Not supported — remove
  // it" with Remove as its only action while the backend ran its queries fine, because the
  // page read the card table and nobody had hand-written a card. The served list is the
  // authority, so a new engine file is truly one file.
  assert.equal(G.isSupported(row({ integration: 'database', public_config: { engine: 'mysql' } }), ENGINES), true)
  const served = [...ENGINES, { id: 'sqlite', name: 'SQLite', default_port: 0 }]
  assert.equal(G.isSupported(row({ integration: 'database', public_config: { engine: 'sqlite' } }), served), true)
  assert.equal(G.isSupported(row({ integration: 'database', public_config: { engine: 'sqlite' } }), ENGINES), false)
})

test('until the catalog has answered, a database row is supported — never a flash of Not supported', () => {
  for (const engine of ['mysql', 'sqlite', 'cockroach']) {
    assert.equal(G.isSupported(row({ integration: 'database', public_config: { engine } }), null), true, engine)
  }
})

// ── a row closed to its reader ───────────────────────────────────────────────

test('a row this person may not use is filed by its served kind: it has no address left', () => {
  const closed = (over) => row({ can_use: false, access: 'restricted', ...over })
  assert.equal(G.groupOf(closed({ integration: 'http', kind: 'source', public_config: { preset: 'sentry' } })), 'sources')
  assert.equal(G.groupOf(closed({ integration: 'database', kind: 'database', public_config: { engine: 'postgres' } })), 'data')
  // A database a server Varic runs reaches (MongoDB) stays under Databases for everyone.
  assert.equal(G.groupOf(closed({ integration: 'mongodb', kind: 'database', public_config: { hosted: 'mongodb' } })), 'data')
})

test('a limited row this person CAN use is grouped exactly as an open one', () => {
  const mine = { can_use: true, access: 'restricted' }
  assert.equal(G.groupOf(row({ ...mine, integration: 'http', kind: 'source', public_config: { url: 'https://x.test/mcp' } })), 'sources')
  assert.equal(G.groupOf(row({ ...mine, integration: 'database', kind: 'database', public_config: { engine: 'postgres' } })), 'data')
  assert.equal(G.groupOf(row({ integration: 'github', kind: '' })), 'varic')
})
