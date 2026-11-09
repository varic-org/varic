/**
 * WHICH DIALECTS RUN — asserted against the servers that decide it, not against a
 * comment claiming the copies were kept in step.
 *
 * There were four hand-maintained answers to one question. Two of them were already
 * wrong when this was written:
 *
 *   - `harnessDefs.ts` carried the ticket-run roster under a comment saying Gemini
 *     rows "stay visible but disabled — the API rejects them" while the array on the
 *     very next line enabled them. The sentence had outlived its value.
 *   - `WorkflowsTab/Inspector.tsx` carried `isLocal ? ['claude', 'codex'] : ['claude']`,
 *     which went stale when `workflow_models._RUNNABLE_DIALECTS` gained Gemini's dialect.
 *     A Google project is SEEDED with a Gemini model in every agent node
 *     (`workflow_store_seed.seed_agent_model`), and the inspector then drew that row
 *     disabled — refusing the configuration it had just written.
 *
 * Every roster the frontend states that a server module owns is read back out of it.
 * There is no endpoint to fetch instead — `GET /harnesses/` returns each row's
 * `runtime` but never which runtimes are runnable — so a pin is the honest mechanism.
 *
 *     cd apps/frontend && npm test
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const { transformSync } = require('esbuild')
const here = dirname(fileURLToPath(import.meta.url))
const ROOT = join(here, '../../..')

const SRC = join(here, '../src/components/runnableRuntimes.ts')
const out = mkdtempSync(join(tmpdir(), 'runnable-'))
writeFileSync(
  join(out, 'runnableRuntimes.mjs'),
  transformSync(readFileSync(SRC, 'utf8'), { loader: 'ts', format: 'esm' }).code,
)
const ui = await import(join(out, 'runnableRuntimes.mjs'))

/** The string literals in a top-level Python assignment — `NAME = frozenset({...})`,
 *  `NAME = [...]`, `NAME = {...}`. Reads the balanced bracket span, so a multi-line
 *  literal is covered; throws rather than returning empty, because a rename upstream
 *  must fail this suite loudly instead of turning it into a vacuous pass. */
function pyRoster(relpath, name) {
  const src = readFileSync(join(ROOT, relpath), 'utf8')
  const m = new RegExp(`^${name}\\s*=`, 'm').exec(src)
  if (!m) throw new Error(`${relpath}: no top-level assignment to ${name}`)
  const open = src.slice(m.index).search(/[[{]/)
  if (open < 0) throw new Error(`${relpath}: ${name} is not a collection literal`)
  let depth = 0
  let end = -1
  for (let i = m.index + open; i < src.length; i++) {
    const c = src[i]
    if (c === '[' || c === '{' || c === '(') depth++
    else if (c === ']' || c === '}' || c === ')') {
      depth--
      if (depth === 0) { end = i; break }
    }
  }
  if (end < 0) throw new Error(`${relpath}: ${name} literal never closes`)
  const found = [...src.slice(m.index, end).matchAll(/'([^']+)'/g)].map(x => x[1])
  if (found.length === 0) throw new Error(`${relpath}: ${name} holds no dialects`)
  return new Set(found)
}

const set = xs => new Set(xs)

/** Every roster the frontend states, and the server constant that owns it. */
const PINS = [
  ['ticketRun', 'services/backend/devtools/api/harnesses.py', 'RUNNABLE_RUNTIMES'],
]

/** The rosters with no server constant to pin: each is EVERY runtime — the ticket-run
 *  CLIs plus `endpoint`, the user's own server. Chat's roster is SERVED (`chat_runtimes`,
 *  pinned by `chat_plane_roster.test.mjs`); this is only its answer while the reply is in
 *  flight, and it singles out no vendor. Workflow agents run every connected vendor on
 *  both planes through the vendor loop. */
const EVERY_RUNTIME = ['chatUnserved', 'localWorkflowAgent', 'cloudWorkflowAgent']
test('every roster the frontend states is pinned to a server that owns it', () => {
  // Guard the guard: a sixth roster added to runnableRuntimes.ts with no pin here would
  // be a fifth uncoordinated copy wearing the new file's name.
  const pinned = set(PINS.map(p => p[0]).concat(EVERY_RUNTIME))
  assert.deepEqual(set(Object.keys(ui.ROSTERS)), pinned)
})

for (const [key, relpath, name] of PINS) {
  test(`${key} equals ${name} in ${relpath}`, () => {
    const server = pyRoster(relpath, name)
    assert.ok(server.size > 0, `${name} is empty`)
    assert.deepEqual(set(ui.ROSTERS[key]), server)
  })
}

for (const key of EVERY_RUNTIME) {
  test(`${key} is every runtime, no vendor singled out`, () => {
    const every = new Set([...pyRoster('services/backend/devtools/api/harnesses.py', 'RUNNABLE_RUNTIMES'), 'endpoint'])
    assert.deepEqual(set(ui.ROSTERS[key]), every)
  })
}

test('the selectors hand back the plane the caller asked for', () => {
  assert.deepEqual(ui.chatRuntimes(undefined), ui.ROSTERS.chatUnserved)
  assert.deepEqual(ui.workflowAgentRuntimes(true), ui.ROSTERS.localWorkflowAgent)
  assert.deepEqual(ui.workflowAgentRuntimes(false), ui.ROSTERS.cloudWorkflowAgent)
  assert.deepEqual(ui.TICKET_RUN_RUNTIMES, ui.ROSTERS.ticketRun)
})

test('no surface keeps a roster of its own', () => {
  // The literal that drifted. A dialect list rebuilt inline anywhere in the app is the
  // defect this file replaced, so its shape is banned rather than just corrected once.
  const inline = /\[\s*'claude'\s*(?:,\s*'(?:codex|pi|endpoint)'\s*)*\]/
  for (const rel of [
    'src/pages/DevToolsPage/Harness/harnessDefs.ts',
    'src/pages/DevToolsPage/WorkflowsTab/Inspector.tsx',
    'src/pages/DevToolsPage/ChatTab/modelState.ts',
  ]) {
    const src = readFileSync(join(here, '..', rel), 'utf8')
    assert.ok(!inline.test(src), `${rel} rebuilt a dialect roster inline`)
  }
})
