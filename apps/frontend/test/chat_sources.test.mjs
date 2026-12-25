// The rows the composer's Sources picker offers, and what is ticked when nobody has chosen
// (R459): the project's dialable sources AND its connected databases, one checkbox each.
// `chat_sources_picker.test.mjs` reads the picker's source text; this EXECUTES the leaf that
// decides the list, because a row missing from it is a connection no turn can be told to
// leave alone.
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
const out = mkdtempSync(join(tmpdir(), 'chat-sources-test-'))
const compile = (src, name, edit = (s) => s) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(edit(readFileSync(join(here, src), 'utf8')), { loader: 'ts', format: 'esm' }).code)
  return file
}

// The leaf's one runtime specifier is the address predicate it shares with Integrations and
// the node's picker, pointed at that util compiled here (source_picker.test.mjs does the same).
const IS_SOURCE = compile('../src/utils/isSource.ts', 'isSource.mjs')
// ...and the one reader of whether this person may use a row.
const HOST = compile('../src/utils/runnerStatus.ts', 'runnerStatus.mjs')
const ACCESS = compile('../src/utils/connectionAccess.ts', 'connectionAccess.mjs', s => s.replace("'./runnerStatus'", `'${HOST}'`))
const { chatSources, defaultSelection, listedOnly, projectSources, projectLine, refusedLine, closedRefusal, GITHUB_SOURCE_LINE, OFFLINE_LINE } = await import(compile(
  '../src/pages/DevToolsPage/ChatTab/chatSources.ts', 'chatSources.mjs',
  s => s.replace("'../../../utils/isSource'", `'${IS_SOURCE}'`).replace("'../../../utils/connectionAccess'", `'${ACCESS}'`),
))

const row = (id, integration, name, public_config, enabled = true) => ({ id, integration, name, public_config, enabled })
const logs = row(1, 'http', 'logs', { transport: 'http', url: 'https://logs.example.test/v1' })
const warehouse = row(2, 'database', 'warehouse', { engine: 'postgres', host: 'db.internal', port: '5432', database: 'app' })
const parked = row(3, 'database', 'parked', { engine: 'postgres', host: 'old.internal', database: 'app' }, false)
const github = { ...row(4, 'github', 'GitHub', { repo: 'o/r' }), state: 'valid' }
const slack = row(5, 'slack', 'slack', {})
const piped = row(6, 'http', 'piped', { transport: 'stdio', url: 'https://piped.example.test' })
const all = [slack, warehouse, github, parked, logs, piped]

test('a connected database is listed beside the sources, with its host under its name', () => {
  assert.deepEqual(chatSources(all.filter(c => c !== github)), [
    { id: '1', name: 'logs', host: 'logs.example.test', mark: 'http' },
    { id: '2', name: 'warehouse', host: 'db.internal', mark: 'postgres' },
  ])
})

// The connected GitHub account is a source of its own: chat reads the repositories it can see.
test('a MongoDB connection (a server Varic runs) is listed with the hosts it reaches', () => {
  const mongo = row(7, 'mongodb', 'orders', { hosted: 'mongodb', read_only: true, hosts: 'db.example:27017' })
  assert.deepEqual(chatSources([mongo]), [{ id: '7', name: 'orders', host: 'db.example:27017', mark: 'mongodb' }])
})

test('a connected GitHub account is listed, saying what a tick lets chat read', () => {
  assert.deepEqual(chatSources([slack, github]), [{ id: '4', name: 'GitHub', host: GITHUB_SOURCE_LINE, mark: 'github', github: true }])
  assert.match(GITHUB_SOURCE_LINE, /repositories this account can read/)
})

test('it is OFF by default, unlike every other row (the owner’s call, 2026-12-09)', () => {
  assert.deepEqual(defaultSelection([github]), [])
  assert.deepEqual(defaultSelection([github, logs]), ['1'])
})

test('GitHub is listed last, after the integrations', () => {
  assert.deepEqual(chatSources(all).map(s => s.name), ['logs', 'warehouse', 'GitHub'])
})

test('a GitHub account switched off, refused or expired is not offered', () => {
  for (const dead of [{ ...github, enabled: false }, { ...github, state: 'invalid' }, { ...github, state: 'expired' }]) {
    assert.deepEqual(chatSources([dead]), [])
  }
  for (const state of ['unchecked', 'stored']) {
    assert.equal(chatSources([{ ...github, state }]).length, 1, `${state} is usable, so it is offered`)
  }
})

test('a database turned off in Integrations is not listed — no turn would query it', () => {
  assert.ok(!chatSources(all).some(s => s.id === '3'))
  assert.deepEqual(chatSources([parked]), [])
})

test('a row is a database by its integration, never by carrying a host', () => {
  const hosted = row(7, 'ssh', 'bastion', { host: 'bastion.internal' })
  assert.deepEqual(chatSources([hosted, slack]), [])
})

test('a source the client cannot dial is still not listed', () => {
  assert.deepEqual(chatSources([piped]), [])
})

test('with nothing chosen, every listed row but GitHub is ticked — the database included', () => {
  assert.deepEqual(defaultSelection(all), ['1', '2'])
})

test('a database row with no config at all is listed with an empty host, not a crash', () => {
  assert.deepEqual(chatSources([row(8, 'database', 'bare', null)]), [{ id: '8', name: 'bare', host: '', mark: 'database' }])
})

// A stored selection outlives the rows it names: a connection deleted in Integrations, or a
// database switched off while ticked. The server refuses a foreign id with a 400 and the
// picker has no row to untick, so the ghost is dropped before it is counted or sent.
test('an id that is no longer a listed row is dropped from the selection', () => {
  const listed = chatSources(all)
  assert.deepEqual(listedOnly(['2', '21', '1', '3', '4'], listed), ['2', '1', '4'])
  assert.deepEqual(listedOnly([], listed), [])
})

test('while the list is unknown the selection is left exactly as stored', () => {
  assert.deepEqual(listedOnly(['2', '21'], null), ['2', '21'])
})

test('nobody having narrowed stays "nobody has narrowed"', () => {
  assert.equal(listedOnly(null, chatSources(all)), null)
  assert.equal(listedOnly(null, null), null)
})

// Projects (`devtools/chat_projects.py`): code chat reads directly. Their rows come FIRST, carry
// the repo, are ticked by default unless their box is
// offline, and a stored tick on one survives a projects read that has not answered (or failed).
test('a project row carries its repo, is flagged, and is on by default', () => {
  const rows = projectSources([{ id: 'project-9', name: 'backend', repo: 'o/backend', online: true }])
  assert.deepEqual(rows, [{ id: 'project-9', name: 'backend', host: projectLine('o/backend'), project: true }])
  assert.match(projectLine('o/backend'), /no GitHub/)
  const api = { id: 'project-3', name: 'api', repo: 'acme/api', online: true }
  assert.deepEqual(defaultSelection([logs, github], [api]), ['project-3', '1'])
})

test('a project whose box is offline is listed, says so, and is never ticked by default', () => {
  const [off] = projectSources([{ id: 'project-5', name: 'web', repo: 'acme/web', online: false }])
  assert.equal(off.offline, true)
  assert.equal(off.host, OFFLINE_LINE)
  assert.deepEqual(defaultSelection([], [{ id: 'project-5', name: 'web', repo: '', online: false }]), [])
})

test('the picker reads projects, then integrations, then GitHub', () => {
  const src = readFileSync(join(here, '../src/pages/DevToolsPage/ChatTab/sourcesState.ts'), 'utf8')
  assert.match(src, /\.\.\.projectSources\(projects \?\? \[\]\),\s*\.\.\.chatSources\(/,
    'projects must come before the connections')
})

test('a ticked project survives an unknown project list, and goes once the list says so', () => {
  assert.deepEqual(listedOnly(['project-9'], [], false), ['project-9'])
  assert.deepEqual(listedOnly(['project-9'], [], true), [])
})

// ── a connection limited to other people ─────────────────────────────────────

// What the server sends of a row its reader may not use: name, kind, state — no address.
const closedDb = { ...row(7, 'database', 'payroll', { engine: 'postgres' }), kind: 'database', access: 'restricted', can_use: false }
const closedSource = { ...row(8, 'http', 'notion', { preset: 'notion' }), kind: 'source', access: 'restricted', can_use: false }
const mine = { ...row(9, 'database', 'ledger', { engine: 'postgres', host: 'ledger.internal' }), kind: 'database', access: 'restricted', can_use: true }

test('a connection this person may not use is not offered, ticked by default or kept from a stored choice', () => {
  const conns = [logs, closedDb, closedSource, mine]
  assert.deepEqual(chatSources(conns).map(s => s.name), ['ledger', 'logs'])
  assert.deepEqual(defaultSelection(conns), ['9', '1'])
  assert.deepEqual(listedOnly(['1', '7', '8', '9'], chatSources(conns)), ['1', '9'])
})

test('one limited to chosen people that this person CAN use looks like any other row', () => {
  assert.deepEqual(chatSources([mine]), [{ id: '9', name: 'ledger', host: 'ledger.internal', mark: 'postgres' }])
})

test('a refused send names what stopped being theirs, from the list as it was', () => {
  const before = chatSources([logs, warehouse, mine])
  const after = chatSources([logs, { ...warehouse, can_use: false }, { ...mine, can_use: false }])
  assert.equal(refusedLine(['1', '2'], before, chatSources([logs, { ...warehouse, can_use: false }])),
    'You can no longer use warehouse. It is unticked now — send again.')
  assert.equal(refusedLine(['1', '2', '9'], before, after),
    'You can no longer use ledger and warehouse. They are unticked now — send again.')
  // Nothing sent went away: the server's own sentence stands.
  assert.equal(refusedLine(['1'], before, after), '')
  assert.equal(refusedLine(undefined, before, after), '')
})

test('only the server refusing a connection swaps the failed turn\'s words', () => {
  assert.equal(closedRefusal('You can no longer use Jira. Untick it in Sources and send again.'), true)
  assert.equal(closedRefusal('You can no longer use Jira and Docs. Untick them in Sources and send again.'), true)
  assert.equal(closedRefusal('The model server did not answer.'), false)
  assert.equal(closedRefusal(''), false)
})
