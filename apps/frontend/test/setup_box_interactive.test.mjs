// Setup on a BOX takes the laptop's path through this page, all of it.
//
// The box streams its conversation's frames and obeys a cancel, so the server reports
// `can_stop: true` and the page draws what it draws locally: the thread, Stop, the composer,
// the `needs_you` question answered by id. Two things are the box's own, and both are here:
//
//   1. THE HAND-OVER. One request cannot follow a twenty-minute run under gunicorn's 300s
//      ceiling, so the server ends it on a `follow` frame naming the body to post next. The
//      client posts it on the same stream: one thread, Stop and the composer still live.
//   2. THE WORDS. A box runs in a sandbox thrown away afterwards, so `sandboxed` keeps the
//      sentences that say so — and keeps "not running now" from being painted red.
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
const outDir = mkdtempSync(join(tmpdir(), 'setup-box-'))
const TAB = join(here, '../src/pages/DevToolsPage/HowToRunTab')
const SVC = join(here, '../src/services/devtoolsService')
const ts = (dir, f) => transformSync(readFileSync(join(dir, f), 'utf8'), { loader: 'ts', format: 'esm' }).code

writeFileSync(join(outDir, 'react_stub.mjs'), 'export const useCallback = f => f\nexport const useMemo = f => f()\n')
writeFileSync(join(outDir, 'ui_stub.mjs'), 'export const toaster = { create() {} }\n')
for (const m of ['setupThread', 'setupAsks', 'setupCopy', 'unwatchedCopy', 'setupConversation', 'runRepoState', 'useSetupGates']) {
  writeFileSync(join(outDir, `${m}.mjs`), ts(TAB, `${m}.ts`)
    .replace(/(['"])\.\/(setupThread|setupAsks|setupCopy|unwatchedCopy|setupConversation|runRepoState|useSetupGates)\1/g, "'./$2.mjs'")
    .replace(/(['"])react\1/g, "'./react_stub.mjs'")
    .replace(/(['"])@varic\/ui\1/g, "'./ui_stub.mjs'"))
}
writeFileSync(join(outDir, 'axios_stub.mjs'), 'export default {}\nexport const csrfHeaders = () => ({})\n')
writeFileSync(join(outDir, 'apiError_stub.mjs'), 'export async function responseDetail(res, fb) { return fb }\n')
writeFileSync(join(outDir, 'streamingApi_stub.mjs'), "export const apiBase = () => 'http://x'\n")
writeFileSync(join(outDir, 'setupFrameEnd.mjs'), ts(SVC, 'setupFrameEnd.ts'))
writeFileSync(join(outDir, 'setupApi.mjs'), ts(SVC, 'setupApi.ts')
  .replace(/(['"])\.\.\/axios\1/, "'./axios_stub.mjs'")
  .replace(/(['"])\.\.\/\.\.\/utils\/apiError\1/, "'./apiError_stub.mjs'")
  .replace(/(['"])\.\/streamingApi\1/, "'./streamingApi_stub.mjs'")
  .replace(/(['"])\.\/setupFrameEnd\1/, "'./setupFrameEnd.mjs'"))

const G = await import(join(outDir, 'useSetupGates.mjs'))
const R = await import(join(outDir, 'runRepoState.mjs'))
const T = await import(join(outDir, 'setupThread.mjs'))
const V = await import(join(outDir, 'setupConversation.mjs'))
const { setupApi } = await import(join(outDir, 'setupApi.mjs'))

const BOX = { supported: true, recipe: null, can_stop: true, sandboxed: true }
const gates = over => G.setupGates({
  status: BOX, thread: T.emptyThread(), recipe: null, streaming: false, serverRun: false, ...over,
})

// ── the laptop's controls ───────────────────────────────────────────────────────────

test('a box run this tab streams has the laptop’s thread and Stop', () => {
  const g = gates({ streaming: true, thread: { ...T.emptyThread(), phase: 'running' } })
  assert.equal(g.canStop, true)
  assert.equal(g.noTranscript, false)
  assert.equal(g.showThread, true)
  assert.equal(g.running, true)
})

test('an ask the box raised outlives the run’s verdict, and is answered by its id', () => {
  let t = T.applyFrame(T.emptyThread(), {
    kind: 'event', event: 'needs_you',
    ask: { id: 'ask-1', kind: 'permission', name: 'docker compose up', why: 'this starts containers' },
  })
  t = T.applyFrame(t, { kind: 'event', event: 'waiting', frame: { kind: 'done', verified: false, asks: [] } })
  const qs = V.pendingQuestions(t, null, false)
  assert.equal(qs.length, 1)
  assert.deepEqual(V.answerPlan(t, qs, [{ id: 'ask-1', option: 'yes' }]).answers, [{ id: 'ask-1', value: 'yes' }])
})

// ── the words ───────────────────────────────────────────────────────────────────────

test('a box project varic knows how to run is not red: nothing stays up in a sandbox', () => {
  const v = R.runRepoState({ ...BOX, runbook: '# how', healthy: null }, T.emptyThread())
  assert.equal(v.tone, 'none')
  assert.doesNotMatch(v.name, /not running now/)
})

test('a box run in flight says where it is happening', () => {
  const v = R.runRepoState({ ...BOX, running: true }, T.emptyThread())
  assert.equal(v.name, 'Setup repo — varic is working this out in a sandbox')
})

// ── the hand-over ───────────────────────────────────────────────────────────────────

test('a `follow` frame is posted back on the same stream, and the run ends once', async () => {
  const posted = []
  const replies = [
    'data: {"kind":"event","event":"scanned"}\n\n' +
      'data: {"kind":"event","event":"follow","body":{"follow":true,"work_id":7,"since":1}}\n\n',
    'data: {"kind":"event","event":"planned","steps":2}\n\ndata: {"kind":"done","verified":true}\n\n',
  ]
  globalThis.fetch = async (_url, init) => {
    posted.push(JSON.parse(init.body))
    return new Response(replies.shift(), { status: 200 })
  }
  const seen = await new Promise(resolve => {
    const out = { frames: [], done: [], errors: [] }
    setupApi.capture(1, [],
      f => out.frames.push(f.event),
      f => { out.done.push(f); resolve(out) },
      d => { out.errors.push(d); resolve(out) })
  })
  assert.deepEqual(posted, [{ approve: [] }, { follow: true, work_id: 7, since: 1 }])
  assert.deepEqual(seen.frames, ['scanned', 'planned'], 'the hand-over itself renders nothing')
  assert.equal(seen.done.length, 1)
  assert.deepEqual(seen.errors, [], 'a hand-over is not a dropped connection')
})
