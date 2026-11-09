/**
 * WHERE THE CHAT PICKER'S ROSTER COMES FROM — the server that will run the turn.
 *
 * THE BUG, twice. The picker kept its own list of which kinds of model chat can run, one
 * per plane. On a project on this computer it offered ChatGPT, Gemini and the person's own
 * server, and the server refused every one of them at send ("GPT-5.6 Luna can't run in
 * chat yet — chat is on Claude…"). On a cloud project it greyed out the same three ("Not
 * available here yet") while the hosted server ran them. Before that it read the list off
 * the Electron bridge instead of the project, and greyed out a server the person had just
 * connected.
 *
 * Every one of those is the same defect: a second answer to a question only the server can
 * answer. `GET /harnesses/` now states it — `chat_runtimes`, read off the gate the stream
 * route itself runs (`devtools/api/chat_modes.py` `chat_runtimes`; the backend's
 * `test_chat_all_models` holds that every runtime it serves is one the route admits) — and
 * this file holds the frontend half: the picker offers what was served, whatever the host
 * or the plane.
 *
 * Run: npm test -w apps/frontend
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'chat-plane-roster-'))

const load = async (src, name) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(readFileSync(join(here, src), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const { chatRuntimes, CHAT_RUNTIMES_UNSERVED } =
  await load('../src/components/runnableRuntimes.ts', 'runnableRuntimes.mjs')

const read = rel => readFileSync(join(here, rel), 'utf8')

test('the picker offers exactly the runtimes the server said it runs', () => {
  const everything = ['claude', 'codex', 'endpoint', 'pi']
  assert.deepEqual(chatRuntimes(everything), everything)
  assert.deepEqual(chatRuntimes(['claude', 'codex']), ['claude', 'codex'])
  // A server lit for nothing says so, and that is not "the server did not say".
  assert.deepEqual(chatRuntimes([]), [])
})

test('a server that states no roster singles out no vendor: every runtime, refused honestly at send', () => {
  assert.deepEqual(chatRuntimes(undefined), CHAT_RUNTIMES_UNSERVED)
  assert.deepEqual(new Set(CHAT_RUNTIMES_UNSERVED), new Set(['claude', 'codex', 'pi', 'endpoint']))
})

test('ChatTab feeds the picker what the server served, not a host or plane fact', () => {
  const src = read('../src/pages/DevToolsPage/ChatTab/modelState.ts')
  const call = /chatRuntimes\(([^)]*)\)/.exec(src)
  assert.ok(call, 'modelState.ts no longer calls chatRuntimes — re-point this gate')
  assert.equal(call[1].trim(), 'servedRuntimes', 'the roster must be the served one')
  assert.match(src, /setServedRuntimes\(d\.chat_runtimes\)/, 'and it is read off GET /harnesses/')
  assert.doesNotMatch(src, /projectIsLocal|isLocalProject/, 'no plane fact decides the chat roster')
})

test('the field is the one the server sends', () => {
  // `join(here, …)`: `test_source_path_refs` resolves these against this file's directory.
  assert.match(
    read('../../../services/backend/devtools/schemas/harnesses.py'),
    /^ {4}chat_runtimes: list\[str\]$/m,
    'HarnessListOut no longer carries chat_runtimes',
  )
  assert.match(
    read('../../../services/backend/devtools/api/harnesses.py'),
    /chat_runtimes=api\.chat_runtimes\(/,
    'GET /harnesses/ no longer fills chat_runtimes from the chat gate',
  )
  assert.match(
    read('../src/services/devtoolsService/projectTypes.ts'),
    /chat_runtimes\?: string\[\]/,
    'HarnessList no longer types chat_runtimes',
  )
})
