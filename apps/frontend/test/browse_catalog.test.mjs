// The catalog is exactly what the engines use, and a stored row finds its own card.
//
// Both answers are invisible when they are wrong, which is why they live in a react-free
// leaf and are executed here rather than eyeballed:
//
// 1. NOTHING IS OFFERED THAT NO RUN READS. A card with no consumer is a form that stores
// a secret and a row that reads "Saved — no check for this one" forever; the seventeen
// that were cut render perfectly and do nothing. So the set is pinned by name, and a
// vendor comes back with its consumer. 2. A ROW MUST FIND ITS OWN LOGO. The backend ships
// ONE `database` manifest whose `engine` field chooses the driver. Get the mapping wrong
// and a row wears the wrong mark — wrong, confident, and invisible to every other gate.
//
// Run: npm test -w apps/frontend

import { loadTs } from '../test-support/ts_bundle.mjs'
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { loadDir } from '../test-support/ts_dir.mjs'

const here = dirname(fileURLToPath(import.meta.url))
// THE DIRECTORY, not one file. `catalog.ts` became `catalog/` (the rows in `entries.ts`, the
// rules in `index.ts`); reading the barrel is what keeps the next split invisible here
// instead of silently testing whatever is left behind in the file this used to name.
const CATALOG_DIR = join(here, '../src/pages/DevToolsPage/IntegrationsTab/catalog')
const C = await loadDir(CATALOG_DIR)
const R = await loadTs('../src/providers/registry.ts')

const entry = id => C.CATALOG_BY_ID[id]

// What the executing plane serves over the catalog route (integrations.catalog.describe()
// .engines). MySQL has NO card: it is one engine file on the backend (R385) and the page
// reads it from here — the row's label, its mark and whether it is supported.
const ENGINES = [
  { id: 'mysql', name: 'MySQL', default_port: 3306 },
  { id: 'postgres', name: 'Postgres', default_port: 5432 },
]
const WITH_SQLITE = [...ENGINES, { id: 'sqlite', name: 'SQLite', default_port: 0 }]

// ── only what the engines use ─────────────────────────────────────────────────────

test('the catalog is exactly the eight things a run reads', () => {
  // github/anthropic: the identities. openai/gemini: the keys the model catalog dispatches
  // on. slack, teams: the chat apps varic answers in. postgres: the Data door's card — the one
  // engine whose field guides were written and whose links were opened. Every OTHER engine
  // is the registry's (R385: one file under services/integrations/database/), reached
  // through the served list and never a card here. mongodb: a server Varic RUNS, its own
  // integration (not `database`), offered in the same Engine select.
  assert.deepEqual(C.CATALOG.map(e => e.id).sort(),
    ['anthropic', 'gemini', 'github', 'mongodb', 'openai', 'postgres', 'slack', 'teams'])
  assert.equal(entry('mysql'), undefined, 'a MySQL card is the hand edit R385 exists to end')
})

test('the browse grid and its rules are gone', () => {
  for (const name of ['offerFor', 'sortedCatalog', 'matches', 'CATEGORIES', 'groupByCategory']) {
    assert.equal(C[name], undefined, `${name} survived the grid's removal`)
  }
})

test('every acts card is a fixed slot or a model account, in the order the page draws them', () => {
  assert.deepEqual(C.IDENTITY_SLOTS.map(s => s.key), ['github', 'slack', 'teams'])
  // Model accounts are reached from Settings → AI providers, not from a slot here.
  // Which ones is the provider registry's (`src/providers/registry.ts`).
  assert.deepEqual([...R.PROVIDER_INTEGRATIONS].sort(), ['anthropic', 'gemini', 'openai'])
  for (const e of C.CATALOG.filter(e => e.role === 'acts')) {
    assert.ok(C.IDENTITY_SLOTS.some(s => s.key === e.id) || R.PROVIDER_INTEGRATIONS.has(e.id),
      `${e.id} acts but has no slot — with no grid, it is a card nobody can reach`)
  }
})

test('a slot and its card ask for the same fields, and the card is one-per-project', () => {
  // Two field lists for GitHub is two places to add a scope to, and one of them is missed.
  for (const slot of C.IDENTITY_SLOTS) {
    const card = entry(slot.key)
    assert.ok(card, `${slot.key} is a fixed slot with no catalog card`)
    assert.equal(card.identity, true, `${slot.key} is a fixed slot the writer would add twice`)
    assert.deepEqual(card.fields, slot.fields, `${slot.key}'s card and slot ask for different fields`)
  }
})

test("Slack's door says Connect", () => {
  assert.equal(entry('slack') && C.IDENTITY_SLOTS.find(s => s.key === 'slack').addLabel, 'Connect')
})

// ── a stored row, back to its card ────────────────────────────────────────────────

test("the Data door's form says what a DATABASE is, over the one shared manifest", () => {
  // "Postgres / Query nodes and migrations" was the wrong title: a database can be any of
  // Postgres, MySQL and many more. The door is "Add database"; the line under it says what
  // the thing is for; the engine is a real select
  // (engine_select.test.mjs), and the door's card is one preset over the one manifest.
  assert.equal(entry('postgres').blurb, 'A database your steps can query.')
  assert.equal(entry('postgres').preset.engine, 'postgres', 'the engine reaches public_config')
  assert.equal(entry('postgres').writes, 'database')
  assert.deepEqual(entry('postgres').fields.map(f => f.key), ['host', 'port', 'database', 'user', 'password', 'verify_tls', 'ca_certificate'])
  assert.equal(entry('postgres').fields.find(f => f.key === 'port').placeholder, '5432')
  assert.equal(C.ENGINE_NOTE, undefined, 'the read-only Engine line and its note are gone')
})

test('the shared database manifest resolves to the engine that wrote it', () => {
  assert.equal(C.markIdOf('database', { engine: 'postgres' }, ENGINES), 'postgres')
  assert.equal(C.markIdOf('database', { engine: 'POSTGRES' }, ENGINES), 'postgres', 'engine is case-folded')
  assert.equal(C.markIdOf('database', { engine: 'mysql' }, ENGINES), 'mysql')
  assert.equal(C.integrationOf(entry('postgres')), 'database')
})

// ── a database row is what the SERVED LIST says it is ─────────────────────────────

test('a row for an engine the plane serves, card or no card, is labelled and marked by the served list', () => {
  // THE DEFECT THIS PINS (architect, 2026-09-18): a new engine file worked on the backend
  // while the page said "Not supported — remove it" and `name · Database` for its rows,
  // until someone hand-wrote a card. The served list is the authority: its name is the
  // label, its id is the mark (VendorMark draws a bordered letter for an id with no svg).
  assert.equal(C.typeLabelOf('database', { engine: 'mysql' }, ENGINES), 'MySQL')
  assert.equal(C.markIdOf('database', { engine: 'mysql' }, ENGINES), 'mysql')
  assert.equal(C.typeLabelOf('database', { engine: 'sqlite' }, WITH_SQLITE), 'SQLite')
  assert.equal(C.markIdOf('database', { engine: 'sqlite' }, WITH_SQLITE), 'sqlite')
  // the door's own engine reads the same whichever list answers
  assert.equal(C.typeLabelOf('database', { engine: 'postgres' }, ENGINES), 'Postgres')
  assert.equal(C.typeLabelOf('database', { engine: 'postgres' }, null), 'Postgres')
})

test('until the catalog has answered, a database row is taken at its word', () => {
  // Never a flash of "Not supported" for the length of a round trip: the mark is the
  // engine's own id and the label its capitalised id, until the served name replaces it.
  assert.equal(C.markIdOf('database', { engine: 'sqlite' }, null), 'sqlite')
  assert.equal(C.typeLabelOf('database', { engine: 'sqlite' }, null), 'Sqlite')
  assert.equal(C.markIdOf('database', { engine: 'mysql' }, null), 'mysql')
})

test('a database row whose engine neither a card nor the served list claims, claims none', () => {
  // It will read Not supported (connection_groups.test.mjs). A row with NO engine claims
  // none whatever the list says: nothing could ever serve an empty engine.
  assert.equal(C.markIdOf('database', { engine: 'cockroach' }, ENGINES), 'database')
  assert.equal(C.typeLabelOf('database', { engine: 'cockroach' }, ENGINES), 'Database')
  for (const engines of [null, ENGINES]) {
    assert.equal(C.markIdOf('database', {}, engines), 'database')
    assert.equal(C.markIdOf('database', { engine: '' }, engines), 'database')
    assert.equal(C.typeLabelOf('database', {}, engines), 'Database')
  }
})

test("a row's Replace opens the card that can write it back", () => {
  // The Data door's card carries the row's own engine — served or not yet answered —
  // so a MySQL row is replaced as MySQL and a SQLite row as SQLite, never as Postgres.
  assert.equal(C.cardOf('database', { engine: 'postgres' }, ENGINES), entry('postgres'))
  const mysql = C.cardOf('database', { engine: 'mysql' }, ENGINES)
  assert.deepEqual(mysql.preset, { engine: 'mysql' })
  assert.equal(mysql.name, 'MySQL')
  const sqlite = C.cardOf('database', { engine: 'sqlite' }, WITH_SQLITE)
  assert.deepEqual(sqlite.preset, { engine: 'sqlite' })
  // before the list has answered, the door itself: the form re-reads the engine from the row
  assert.equal(C.cardOf('database', { engine: 'sqlite' }, null), entry('postgres'))
  // a url-bearing row, preset or not, edits through the by-address entry
  assert.equal(C.cardOf('http', { url: 'https://mcp.sentry.dev/mcp', preset: 'sentry' }, ENGINES), C.BY_ADDRESS)
  assert.equal(C.cardOf('http', { url: 'https://logs.acme.com/mcp' }, null), C.BY_ADDRESS)
  // a slot's row is its card; a cut vendor has none
  assert.equal(C.cardOf('github', {}, null), entry('github'))
  assert.equal(C.cardOf('datadog', {}, ENGINES), undefined)
  assert.equal(C.cardOf('database', { engine: 'cockroach' }, ENGINES), undefined)
})

test('a row for a vendor that was cut still names what it was', () => {
  assert.equal(C.markIdOf('datadog', {}, ENGINES), 'datadog')
  assert.equal(entry('datadog'), undefined)
  assert.equal(C.typeLabelOf('datadog', {}, ENGINES), 'Datadog')
})

test('every other integration is its own card id — no mapping table', () => {
  for (const id of ['github', 'anthropic', 'openai', 'gemini', 'slack']) {
    assert.equal(C.markIdOf(id, {}, ENGINES), id)
    assert.equal(C.integrationOf(entry(id)), id)
  }
})

test('a row saved from a preset wears the preset\'s mark, and only while it has an address', () => {
  // `public_config.preset` is a fact about where the row's address came from; the mark
  // follows it so a Sentry row is not a bordered "S". It is read only on a url-bearing row:
  // a preset with no address is a row nothing dials, and a logo there would be a claim.
  const url = 'https://mcp.sentry.dev/mcp'
  assert.equal(C.markIdOf('http', { url, preset: 'sentry' }, null), 'sentry')
  assert.equal(C.markIdOf('http', { url, preset: '' }, null), 'http')
  assert.equal(C.markIdOf('http', { url, preset: 7 }, null), 'http', 'a non-string preset is no preset')
  assert.equal(C.markIdOf('http', { preset: 'sentry' }, null), 'http', 'no address, no mark')
  assert.equal(C.markIdOf('http', { url: '  ', preset: 'sentry' }, null), 'http', 'a blank address is no address')
})

test('the type after a url-bearing row\'s name is the address HOST, preset or not', () => {
  // `Sentry · mcp.sentry.dev` and `acme logs · logs.acme.com` — the host is what tells two
  // rows apart, and it is what the node's picker shows for the same row.
  assert.equal(C.typeLabelOf('http', { url: 'https://mcp.sentry.dev/mcp', preset: 'sentry' }, null), 'mcp.sentry.dev')
  assert.equal(C.typeLabelOf('http', { url: 'https://logs.acme.com/mcp' }, null), 'logs.acme.com')
  assert.equal(C.typeLabelOf('http', { url: 'http://127.0.0.1:1/mcp' }, null), '127.0.0.1:1', 'the port is kept')
  assert.equal(C.typeLabelOf('http', { url: 'not a url' }, null), 'not a url', 'an unparseable address is shown raw')
  assert.equal(C.typeLabelOf('database', { engine: 'postgres' }, ENGINES), 'Postgres', 'a row with no address is unchanged')
})

test('add by address is reachable by id and is NOT a card', () => {
  // A vendor card is a thing you connect TO; "any server, by URL" is a MECHANISM with its
  // own door — but a row created by address still has to find its own label.
  assert.ok(C.CATALOG_BY_ID.http, 'a by-address row cannot find its own card')
  assert.equal(C.CATALOG.find(e => e.id === 'http'), undefined, 'the mechanism is in the card list')
  assert.equal(C.typeLabelOf('http', {}, null), 'By address')
})

test('every entry is well formed and unique', () => {
  const ids = new Set()
  for (const e of C.CATALOG) {
    assert.ok(e.id && e.name && e.blurb, `${e.id} is missing a name or a blurb`)
    // GitHub's row in Integrations draws its own token lane; no catalog form reaches it.
    if (e.id !== 'github') assert.ok(e.fields.length > 0, `${e.id} asks for nothing — its form would be empty`)
    assert.ok(e.role === 'acts' || e.role === 'reads', `${e.id} has no role`)
    assert.ok(!ids.has(e.id), `duplicate catalog id ${e.id}`)
    ids.add(e.id)
    const keys = new Set(e.fields.map(f => f.key))
    assert.equal(keys.size, e.fields.length, `${e.id} has two fields with the same key`)
  }
})

test('the retired ?section=credentials deep link still lands on GitHub', () => {
  assert.equal(C.focusedSlot('credentials'), 'github')
  assert.equal(C.focusedSlot('anthropic'), null)  // moved to Settings → AI providers
  assert.equal(C.focusedSlot('slack'), 'slack')
  assert.equal(C.focusedSlot('nope'), null)
  assert.equal(C.focusedSlot(undefined), null)
})

// ── the Engine select offers MongoDB, a server Varic runs ─────────────────────────

test('the Engine select is the served engines, then the hosted servers — MongoDB last', () => {
  const catalog = {
    engines: [{ id: 'mysql', name: 'MySQL', default_port: 3306 }, { id: 'postgres', name: 'Postgres', default_port: 5432 }],
    presets: [], trackers: [], hosted: [{ id: 'mongodb', name: 'MongoDB' }],
  }
  const { options, ready } = C.engineChoices('postgres', C.engineList(catalog))
  assert.equal(ready, true)
  assert.deepEqual(options.map(o => o.label), ['MySQL', 'Postgres', 'MongoDB'])
  assert.equal(C.engineList(null), null)
  // an older server with no `hosted` answer offers the engines alone
  assert.deepEqual(C.engineList({ ...catalog, hosted: undefined }).map(e => e.id), ['mysql', 'postgres'])
})

test('choosing MongoDB opens its own card: Name, Connection string, Read only — no host or port', () => {
  const card = C.cardForEngine(C.DATABASE_DOOR, 'mongodb', C.engineList({ engines: [], presets: [], trackers: [], hosted: [{ id: 'mongodb', name: 'MongoDB' }] }))
  assert.equal(C.integrationOf(card), 'mongodb')
  assert.deepEqual(card.preset, { hosted: 'mongodb' })
  assert.deepEqual(card.fields.map(f => [f.key, f.label, Boolean(f.secret), Boolean(f.checkbox)]), [
    ['connection_string', 'Connection string', true, false],
    ['read_only', 'Read only', false, true],
  ])
  const cs = card.fields[0]
  assert.equal(cs.placeholder, 'mongodb+srv://user:password@cluster0.example.mongodb.net/')
  assert.deepEqual(cs.help.steps, [
    'Make a database user for Varic with the read role only.',
    'A team project connects from Varic’s servers — add their address to your Atlas IP access list.',
  ])
  assert.equal(cs.help.docsUrl, 'https://www.mongodb.com/docs/manual/reference/connection-string/')
  assert.equal(cs.help.docsLabel, 'MongoDB: connection strings')
  assert.equal(card.fields[1].note,
    'Varic checks the user’s permissions when you save and every time it connects, and refuses a user that can change data.')
})
