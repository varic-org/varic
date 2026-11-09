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
const { chatSources, defaultSelection, listedOnly } = await import(compile(
  '../src/pages/DevToolsPage/ChatTab/chatSources.ts', 'chatSources.mjs',
  s => s.replace("'../../../utils/isSource'", `'${IS_SOURCE}'`),
))

const row = (id, integration, name, public_config, enabled = true) => ({ id, integration, name, public_config, enabled })
const logs = row(1, 'http', 'logs', { transport: 'http', url: 'https://logs.example.test/v1' })
const warehouse = row(2, 'database', 'warehouse', { engine: 'postgres', host: 'db.internal', port: '5432', database: 'app' })
const parked = row(3, 'database', 'parked', { engine: 'postgres', host: 'old.internal', database: 'app' }, false)
const github = row(4, 'github', 'github', { repo: 'o/r' })
const slack = row(5, 'slack', 'slack', {})
const piped = row(6, 'http', 'piped', { transport: 'stdio', url: 'https://piped.example.test' })
const all = [slack, warehouse, github, parked, logs, piped]

test('a connected database is listed beside the sources, with its host under its name', () => {
  assert.deepEqual(chatSources(all), [
    { id: '1', name: 'logs', host: 'logs.example.test' },
    { id: '2', name: 'warehouse', host: 'db.internal' },
  ])
})

test('a database turned off in Integrations is not listed — no turn would query it', () => {
  assert.ok(!chatSources(all).some(s => s.id === '3'))
  assert.deepEqual(chatSources([parked]), [])
})

test('a row is a database by its integration, never by carrying a host', () => {
  const hosted = row(7, 'ssh', 'bastion', { host: 'bastion.internal' })
  assert.deepEqual(chatSources([hosted, github, slack]), [])
})

test('a source the client cannot dial is still not listed', () => {
  assert.deepEqual(chatSources([piped]), [])
})

test('with nothing chosen, every listed row is ticked — the database included', () => {
  assert.deepEqual(defaultSelection(all), ['1', '2'])
})

test('a database row with no config at all is listed with an empty host, not a crash', () => {
  assert.deepEqual(chatSources([row(8, 'database', 'bare', null)]), [{ id: '8', name: 'bare', host: '' }])
})

// A stored selection outlives the rows it names: a connection deleted in Integrations, or a
// database switched off while ticked. The server refuses a foreign id with a 400 and the
// picker has no row to untick, so the ghost is dropped before it is counted or sent.
test('an id that is no longer a listed row is dropped from the selection', () => {
  const listed = chatSources(all)
  assert.deepEqual(listedOnly(['2', '21', '1', '3'], listed), ['2', '1'])
  assert.deepEqual(listedOnly([], listed), [])
})

test('while the list is unknown the selection is left exactly as stored', () => {
  assert.deepEqual(listedOnly(['2', '21'], null), ['2', '21'])
})

test('nobody having narrowed stays "nobody has narrowed"', () => {
  assert.equal(listedOnly(null, chatSources(all)), null)
  assert.equal(listedOnly(null, null), null)
})
