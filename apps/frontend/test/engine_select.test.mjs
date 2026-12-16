// The database form's Engine select, decided without a DOM: which rows it offers, whether
// it may be touched yet, which card a chosen engine writes through, and what the port field
// suggests. The React half (InstallForm.tsx) renders what these decide.
//
// The rows come from the executing plane's registry over the catalog route (R383: never a
// list kept in TypeScript), so the one thing that must not happen is the control lying while
// that answer is in flight — an empty list, or a flash of one. And a chosen engine must be
// what reaches `public_config.engine`, which happens through its CARD (integrationOf +
// preset), so the card rule is pinned beside the rows rule.
//
// Pure-logic tests in the frontend's `node --test test/` convention (see
// browse_catalog.test.mjs): esbuild strips the types and node's built-in runner executes.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { loadDir } from '../test-support/ts_dir.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const CATALOG_DIR = join(here, '../src/pages/DevToolsPage/IntegrationsTab/catalog')
const C = await loadDir(CATALOG_DIR)

// What both planes serve today (integrations.catalog.describe().engines), sorted by id.
const ENGINES = [
  { id: 'mysql', name: 'MySQL', default_port: 3306 },
  { id: 'postgres', name: 'Postgres', default_port: 5432 },
]
const door = C.CATALOG_BY_ID.postgres

// ── the rows ─────────────────────────────────────────────────────────────────

test('until the catalog answers: disabled, showing only the engine the form opened on', () => {
  assert.deepEqual(C.engineChoices('postgres', null),
    { options: [{ value: 'postgres', label: 'Postgres' }], ready: false })
  // its id, bare: the served name is the only name it has, and it has not arrived
  assert.deepEqual(C.engineChoices('mysql', null),
    { options: [{ value: 'mysql', label: 'mysql' }], ready: false })
})

test("once it has answered: exactly the registry's engines, by name, and enabled", () => {
  assert.deepEqual(C.engineChoices('postgres', ENGINES), {
    options: [{ value: 'mysql', label: 'MySQL' }, { value: 'postgres', label: 'Postgres' }],
    ready: true,
  })
})

test('an engine the plane no longer serves keeps its line, so a row can still SHOW it', () => {
  const { options, ready } = C.engineChoices('cockroach', ENGINES)
  assert.equal(ready, true)
  assert.deepEqual(options[0], { value: 'cockroach', label: 'cockroach' })
  assert.equal(options.length, 3)
})

test('editing a saved row offers only engines that save the same kind of row', () => {
  const served = [...ENGINES, { id: 'mongodb', name: 'MongoDB', default_port: 0 }]
  const ids = (current, editing) => C.engineChoices(current, served, editing).options.map(o => o.value)
  // a new connection may become any of them
  assert.deepEqual(ids('postgres', false), ['mysql', 'postgres', 'mongodb'])
  // a saved Postgres or MySQL row is a database row: MongoDB is a different integration
  assert.deepEqual(ids('postgres', true), ['mysql', 'postgres'])
  assert.deepEqual(ids('mysql', true), ['mysql', 'postgres'])
  // a saved engine this plane no longer serves still shows, beside the database engines
  assert.deepEqual(ids('cockroach', true), ['cockroach', 'mysql', 'postgres'])
  // a hosted row offers only itself
  assert.deepEqual(ids('mongodb', true), ['mongodb'])
})

// ── the card, which is what posts the engine id ───────────────────────────────

test('a chosen engine writes through a card whose preset is the engine id', () => {
  // MySQL has no card of its own (R385: an engine is one file, on the backend); the door's
  // card carries it, under the served id and name, to the one shared manifest.
  const mysql = C.cardForEngine(door, 'mysql', ENGINES)
  assert.equal(C.CATALOG_BY_ID.mysql, undefined)
  assert.deepEqual(mysql.preset, { engine: 'mysql' })
  assert.equal(mysql.id, 'mysql')
  assert.equal(mysql.name, 'MySQL')
  assert.equal(C.integrationOf(mysql), 'database', 'still the one shared manifest')
  assert.equal(C.cardForEngine(door, 'postgres', ENGINES), door)
})

test("an engine the registry serves is saved under its own id, with the door's fields and none of its guides", () => {
  // The door's guides were written for Postgres and their links opened there; a Postgres
  // manual under a SQLite form sends the reader to the wrong page. A guide arrives with a
  // card of its own — until then the fields are the five, bare.
  const served = [...ENGINES, { id: 'sqlite', name: 'SQLite', default_port: 0 }]
  for (const [id, engines] of [['sqlite', served], ['mysql', ENGINES]]) {
    const card = C.cardForEngine(door, id, engines)
    assert.deepEqual(card.preset, { engine: id })
    assert.equal(card.writes, 'database')
    assert.deepEqual(card.fields.map(f => f.key), door.fields.map(f => f.key), `${id}: the door's five fields`)
    for (const f of card.fields) assert.equal(f.help, undefined, `${id}/${f.key}: a Postgres manual under another engine's form`)
  }
  assert.ok(door.fields.some(f => f.help), 'the door itself keeps its guides')
})

test('before the catalog answers, the card is the door the form opened on', () => {
  assert.equal(C.cardForEngine(door, 'postgres', null), door)
  assert.equal(C.cardForEngine(door, 'mysql', null), door)
})

// ── the port ─────────────────────────────────────────────────────────────────

test("the port field suggests the chosen engine's default port once the catalog has said it", () => {
  const port = door.fields.find(f => f.key === 'port')
  assert.equal(C.fieldPlaceholder(port, 'mysql', ENGINES), '3306')
  assert.equal(C.fieldPlaceholder(port, 'postgres', ENGINES), '5432')
  assert.equal(C.fieldPlaceholder(port, 'postgres', null), '5432', "the card's own until then")
  const mysqlPort = C.cardForEngine(door, 'mysql', ENGINES).fields.find(f => f.key === 'port')
  assert.equal(C.fieldPlaceholder(mysqlPort, 'mysql', ENGINES), '3306', "the served default, not the door's")
})

test('every other field keeps its own placeholder, engine or no engine', () => {
  const host = door.fields.find(f => f.key === 'host')
  assert.equal(C.fieldPlaceholder(host, 'mysql', ENGINES), 'db.example.com')
  assert.equal(C.fieldPlaceholder(door.fields.find(f => f.key === 'database'), 'mysql', ENGINES), '')
})
