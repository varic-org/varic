// How to run is never just its title, and never offers a run that cannot start (real local
// e2e, 2026-09-28):
//
//   · a file an older build left (no runbook, no transcript) is SAID: what it is and whether
//     its check passes, with the first-time chooser to set it up again
//   · whatever status says, an empty page gets a sentence and a way on
//   · with no Claude connected, "Try it yourself" and send are off, and the page says where
//     to connect it — the checklist's own Integrations destination, in the same words
//   · a press that failed before anything ran does not use up the first-time chooser
//
// Run: node --test test/setup_never_blank.test.mjs

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'setup-never-blank-'))
const TAB = join(here, '../src/pages/DevToolsPage/HowToRunTab')
const ONB = join(here, '../src/pages/DevToolsPage/Onboarding')
const ts = (dir, f) => transformSync(readFileSync(join(dir, f), 'utf8'), { loader: 'ts', format: 'esm' }).code

writeFileSync(join(outDir, 'react_stub.mjs'), 'export const useCallback = f => f\nexport const useMemo = f => f()\n')
writeFileSync(join(outDir, 'ui_stub.mjs'), 'export const toaster = { create() {} }\n')
const LEAVES = ['setupThread', 'setupAsks', 'setupCopy', 'unwatchedCopy', 'setupConversation', 'useSetupGates']
for (const m of LEAVES) {
  writeFileSync(join(outDir, `${m}.mjs`), ts(TAB, `${m}.ts`)
    .replace(new RegExp(`(['"])\\./(${LEAVES.join('|')})\\1`, 'g'), "'./$2.mjs'")
    .replace(/(['"])react\1/g, "'./react_stub.mjs'")
    .replace(/(['"])@varic\/ui\1/g, "'./ui_stub.mjs'"))
}
writeFileSync(join(outDir, 'onboardingState.mjs'), ts(ONB, 'onboardingState.ts'))

const T = await import(join(outDir, 'setupThread.mjs'))
const V = await import(join(outDir, 'setupConversation.mjs'))
const G = await import(join(outDir, 'useSetupGates.mjs'))
const S = await import(join(outDir, 'onboardingState.mjs'))

// `/setup/status/` for the owner's project 4: a root setup.varic.json, nothing else.
const legacy = (extra = {}) => ({
  supported: true, recipe: null, running: false, first_time: true, transcript: [],
  runbook: '', runbook_path: '/r/.varic/SETUP.md', app_url: 'http://localhost:5173',
  replayable: false, healthy: false,
  health_details: [{ kind: 'http_ok', passed: false, detail: 'answered 200 but not with the app' }],
  ...extra,
})

test('an earlier setup file is shown for what it is, with its check verdict', () => {
  assert.equal(V.resultKind(T.emptyThread(), legacy(), null), 'earlier')
  assert.match(V.EARLIER_TITLE, /earlier setup file was found/)
  assert.equal(V.earlierLine(legacy()), 'Its check fails: answered 200 but not with the app.')
  const passing = legacy({ healthy: true, health_details: [{ kind: 'http_ok', passed: true, detail: 'ok' }] })
  assert.equal(V.earlierLine(passing), 'Its check passes: the app answers at http://localhost:5173.')
  assert.match(V.earlierLine(legacy({ health_details: [] })), /no check/)
})

test('the earlier file does not hide the first-time chooser', () => {
  const g = G.setupGates({ status: legacy(), thread: T.emptyThread(), recipe: null, streaming: false, serverRun: false })
  assert.equal(g.chooser, true)
})

test('a runbook, saved or streamed, still wins over the earlier-file note', () => {
  assert.equal(V.resultKind({ ...T.emptyThread(), runbook: '# Run' }, legacy(), null), 'runbook')
  assert.equal(V.resultKind(T.emptyThread(), legacy({ runbook: '# Run' }), null), 'saved')
  assert.equal(V.resultKind(T.emptyThread(), { supported: true, recipe: null }, null), 'none')
})

test('whatever status says, a page with nothing on it gets a sentence', () => {
  const quiet = { chooser: false, chosen: '', lastAttempt: '', queued: false, threadVisible: false, result: 'none' }
  assert.equal(V.pageBlank(quiet), true)
  assert.match(V.NOTHING_YET, /Nothing is recorded/)
  for (const [k, v] of [['chooser', true], ['chosen', 'Try it yourself'], ['lastAttempt', 'x'], ['queued', true], ['threadVisible', true], ['result', 'earlier'], ['result', 'saved']]) {
    assert.equal(V.pageBlank({ ...quiet, [k]: v }), false, `${k} is on screen`)
  }
})

test('with no Claude connected, the page says so and links where the checklist does', () => {
  const local = (state) => ({ complete: false, total: 4, poll_s: 5, workspace_id: null, box: null, done_count: 0,
    steps: [{ key: 'credentials', state, title: 'Connect Claude', detail: '', reason: '', action: null },
      { key: 'repo', state: 'done', title: 'Project folder', detail: '', reason: '', action: null }] })
  const gate = S.modelMissing(local('todo'))
  assert.deepEqual(gate, { title: 'Connect Claude', line: 'Connect Claude first. Setup runs on this project’s AI.', server: false, harness: false })
  assert.equal(S.modelMissing(local('done')), null)
  assert.equal(S.modelMissing(null), null, 'unknown is not missing: nothing is disabled on a guess')
  assert.deepEqual(S.trailFor(local('todo').steps[0]), { kind: 'go', tab: 'settings', section: 'providers', label: 'Connect Claude' })
  // The words are the step's: a project that runs on OpenAI or its own server never reads Claude.
  const titled = (title) => ({ ...local('todo'), steps: [{ ...local('todo').steps[0], title }, local('todo').steps[1]] })
  assert.equal(S.modelMissing(titled('Connect OpenAI')).line, 'Connect OpenAI first. Setup runs on this project’s AI.')
  assert.deepEqual(S.modelMissing(titled('Test your server')).server, true)
  // Nothing chosen: the button opens the project's Settings → AI, where the AI is chosen.
  const none = { ...local('todo').steps[0], title: 'Choose this project’s AI', reason: 'Pick the AI that builds this project in Settings → AI.' }
  assert.equal(S.modelMissing({ ...local('todo'), steps: [none, local('todo').steps[1]] }).harness, true)
  assert.deepEqual(S.trailFor(none), { kind: 'go', tab: 'settings', section: 'providers', label: 'Choose this project’s AI' })
  assert.equal('CONNECT_CLAUDE_FIRST' in V, false, 'no Claude-only sentence is left to reach for')
  // The AI is ready but setup is blocked with nothing to connect: the step's own sentence, no button.
  const SERVER = 'qwen3:8b hasn’t passed Test server on this project’s server yet.'
  const ready = { ...local('done'), steps: [...local('done').steps,
    { key: 'setup', state: 'blocked', title: 'Setup', detail: 'x', reason: SERVER, action: null }] }
  assert.deepEqual(S.modelMissing(ready), { title: '', line: SERVER, server: false })
})

test('a press that failed before anything ran leaves the chooser up', () => {
  const failed = { ...T.emptyThread(), phase: 'failed', error: 'This project has no Claude connection.' }
  const g = G.setupGates({ status: legacy(), thread: failed, recipe: null, streaming: false, serverRun: false })
  assert.equal(g.chooser, true)
  const ran = { ...failed, steps: [{ id: 'npm install', state: 'failed' }] }
  assert.equal(G.setupGates({ status: legacy(), thread: ran, recipe: null, streaming: false, serverRun: false }).chooser, false,
    'a run that did something is a run')
})
