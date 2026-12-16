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
const { chatSources, defaultSelection, listedOnly, projectSources, projectLine, GITHUB_SOURCE_LINE, OFFLINE_LINE, teamGithubLine, teamDatabaseLine } = await import(compile(
  '../src/pages/DevToolsPage/ChatTab/chatSources.ts', 'chatSources.mjs',
  s => s.replace("'../../../utils/isSource'", `'${IS_SOURCE}'`),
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

// In the desktop app the TEAM'S GitHub (connected on its Varic server, read through it) is a
// row too: its own id, and a line saying whose it is. This computer's own GitHub wins.
const team = { id: 'team-12', name: 'GitHub', usable: true }

test('the team’s GitHub is a row when this computer has none of its own, labelled as the team’s', () => {
  assert.deepEqual(chatSources([slack, logs], team, 'Acme'), [
    { id: '1', name: 'logs', host: 'logs.example.test', mark: 'http' },
    { id: 'team-12', name: 'GitHub', host: 'Acme’s GitHub · the repositories it can read', github: true, mark: 'github' },
  ])
  assert.equal(teamGithubLine('Acme'), 'Acme’s GitHub · the repositories it can read')
  assert.deepEqual(defaultSelection([logs], team), ['1'])
  // A stored tick on it survives while it is listed, and is dropped once it is not.
  assert.deepEqual(listedOnly(['team-12', '9'], chatSources([logs], team, 'Acme')), ['team-12'])
  assert.deepEqual(listedOnly(['team-12'], chatSources([logs], null)), [])
})

test('this computer’s own GitHub wins: one GitHub row, never two', () => {
  assert.deepEqual(chatSources([github], team, 'Acme'), [{ id: '4', name: 'GitHub', host: GITHUB_SOURCE_LINE, mark: 'github', github: true }])
  // Its own, refused by GitHub, is still the one the turn names: the team's is not offered beside it.
  assert.deepEqual(chatSources([{ ...github, state: 'invalid' }], team, 'Acme'), [])
  // Switched off, it acts for nothing, so the team's is the source.
  assert.deepEqual(chatSources([{ ...github, enabled: false }], team, 'Acme').map(s => s.id), ['team-12'])
})

test('a team GitHub that cannot be read, or none, is no row', () => {
  assert.deepEqual(chatSources([logs], { ...team, usable: false }, 'Acme').map(s => s.id), ['1'])
  assert.deepEqual(chatSources([logs], null, 'Acme').map(s => s.id), ['1'])
  assert.deepEqual(chatSources([logs]).map(s => s.id), ['1'])
})

// The TEAM'S databases (`devtools/team_databases.py`): queried on the Varic server, one row each,
// ticked by default like every database, and a connection of this computer by the same name wins.
const billing = { id: 'team-31', name: 'billing', engine: 'Postgres' }

test('the team’s databases are rows, on by default, and a local connection of the same name wins', () => {
  assert.deepEqual(chatSources([logs], null, 'Acme', [billing]), [
    { id: 'team-31', name: 'billing', host: 'Acme’s database · queried on your Varic server', mark: 'postgres' },
    { id: '1', name: 'logs', host: 'logs.example.test', mark: 'http' },
  ])
  assert.equal(teamDatabaseLine('Acme'), 'Acme’s database · queried on your Varic server')
  assert.deepEqual(defaultSelection([logs], null, [], [billing]), ['team-31', '1'])
  assert.deepEqual(chatSources([{ ...warehouse, name: 'Billing' }], null, 'Acme', [billing]).map(s => s.id), ['2'])
  // Unticked, it stays unticked; gone from the team, its stored tick is dropped.
  assert.deepEqual(listedOnly(['1'], chatSources([logs], null, 'Acme', [billing])), ['1'])
  assert.deepEqual(listedOnly(['team-31'], chatSources([logs])), [])
})

// Projects (`devtools/chat_projects.py`): code chat reads directly. Their rows come FIRST, carry
// the repo and the Projects page's Cloud/Local pill, are ticked by default unless their box is
// offline, and a stored tick on one survives a projects read that has not answered (or failed).
test('a project row carries its repo and pill, is flagged, and is on by default', () => {
  const rows = projectSources([{ id: 'project-9', name: 'backend', repo: 'o/backend', mode: 'local', online: true }])
  assert.deepEqual(rows, [{ id: 'project-9', name: 'backend', host: projectLine('o/backend'), project: true, mode: 'local' }])
  assert.match(projectLine('o/backend'), /no GitHub/)
  const team = { id: 'project-team-3', name: 'api', repo: 'acme/api', mode: 'cloud', online: true }
  assert.deepEqual(defaultSelection([logs, github], null, [team]), ['project-team-3', '1'])
})

test('a project whose box is offline is listed, says so, and is never ticked by default', () => {
  const [off] = projectSources([{ id: 'project-5', name: 'web', repo: 'acme/web', mode: 'cloud', online: false }])
  assert.equal(off.offline, true)
  assert.equal(off.host, OFFLINE_LINE)
  assert.deepEqual(defaultSelection([], null, [{ id: 'project-5', name: 'web', repo: '', online: false }]), [])
})

test('the picker reads projects, then integrations, then GitHub', () => {
  const src = readFileSync(join(here, '../src/pages/DevToolsPage/ChatTab/sourcesState.ts'), 'utf8')
  assert.match(src, /\.\.\.projectSources\(projects \?\? \[\]\),\s*\.\.\.chatSources\(/,
    'projects must come before the connections')
})

test('a ticked project survives an unknown project list, and goes once the list says so', () => {
  assert.deepEqual(listedOnly(['project-9'], [], true, false), ['project-9'])
  assert.deepEqual(listedOnly(['project-9'], [], true, true), [])
})
