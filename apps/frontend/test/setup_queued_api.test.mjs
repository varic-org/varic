// A Setup press with no box connected comes back 202 `{state: 'queued'}` and NO stream (R425).
//
// The one setup client treated any `res.ok` as a stream, so a 202 JSON body was read as a
// stream with no frames in it and reported "The connection dropped before setup finished" —
// a queued press told it had failed. This runs the REAL `setupApi.ts` against a stub fetch.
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
const outDir = mkdtempSync(join(tmpdir(), 'setup-queued-api-'))
const SRC = join(here, '../src/services/devtoolsService')

const ts = f => transformSync(readFileSync(join(SRC, f), 'utf8'), { loader: 'ts', format: 'esm' }).code
writeFileSync(join(outDir, 'axios_stub.mjs'), 'export default {}\nexport const csrfHeaders = () => ({})\n')
writeFileSync(join(outDir, 'apiError_stub.mjs'),
  'export async function responseDetail(res, fb) { try { return (await res.json()).detail ?? fb } catch { return fb } }\n')
writeFileSync(join(outDir, 'streamingApi_stub.mjs'), "export const apiBase = () => 'http://x'\n")
writeFileSync(join(outDir, 'setupFrameEnd.mjs'), ts('setupFrameEnd.ts'))
writeFileSync(join(outDir, 'setupApi.mjs'), ts('setupApi.ts')
  .replace(/(['"])\.\.\/axios\1/, "'./axios_stub.mjs'")
  .replace(/(['"])\.\.\/\.\.\/utils\/apiError\1/, "'./apiError_stub.mjs'")
  .replace(/(['"])\.\/streamingApi\1/, "'./streamingApi_stub.mjs'")
  .replace(/(['"])\.\/setupFrameEnd\1/, "'./setupFrameEnd.mjs'"))
const { setupApi } = await import(join(outDir, 'setupApi.mjs'))

function press(response) {
  globalThis.fetch = async () => response
  return new Promise(resolve => {
    const seen = { frames: [], done: [], errors: [], queued: [] }
    setupApi.capture(1, [],
      f => seen.frames.push(f),
      f => { seen.done.push(f); resolve(seen) },
      d => { seen.errors.push(d); resolve(seen) },
      q => { seen.queued.push(q); resolve(seen) })
  })
}

test('a 202 is a queued press, not a dropped connection', async () => {
  const body = { state: 'queued', work_id: 7, reason: 'No worker is connected…' }
  const seen = await press(new Response(JSON.stringify(body), { status: 202 }))
  assert.deepEqual(seen.queued, [body])
  assert.deepEqual(seen.errors, [], 'a queued press must never read as a failure')
  assert.deepEqual(seen.frames, [])
})

test('a refusal is still a refusal', async () => {
  const seen = await press(new Response(JSON.stringify({ detail: 'No GitHub.' }), { status: 400 }))
  assert.deepEqual(seen.errors, ['No GitHub.'])
  assert.deepEqual(seen.queued, [])
})

test('a stream is still a stream', async () => {
  const sse = 'data: {"kind":"event","event":"still_working"}\n\ndata: {"kind":"done","verified":true}\n\n'
  const seen = await press(new Response(sse, { status: 200 }))
  assert.equal(seen.done.length, 1)
  assert.deepEqual(seen.queued, [])
})

test('a message sent while a Stop lands is kept for the next run, on the desktop too', async () => {
  // A cloud project on the desktop: the orchestrator relays the cloud's 202 body raw under a
  // 200 stream. It is still the "kept for the next run" answer, never a run that started.
  for (const res of [
    new Response(JSON.stringify({ next: true }), { status: 202 }),
    new Response(JSON.stringify({ next: true }), { status: 200 }),
  ]) {
    globalThis.fetch = async () => res
    const seen = await new Promise(resolve => {
      const s = { opened: 0, next: 0, lost: [] }
      setupApi.talk(1, { say: 'use sqlite' }, () => {}, () => {}, () => {}, () => {}, {
        onOpen: () => { s.opened += 1 },
        onNext: () => { s.next += 1; resolve(s) },
        onLost: d => { s.lost.push(d); resolve(s) },
      })
    })
    assert.deepEqual(seen, { opened: 0, next: 1, lost: [] })
  }
})

test('a 202 with asks is setup asking which branch, not a queued press', async () => {
  const ask = { id: 'branch-1', kind: 'question', question: 'Is `develop` your main branch?', options: ['Yes, use `develop`'], recommended: 'Yes, use `develop`' }
  // Raw 202, and the desktop's relay of a cloud 202 under a 200 stream.
  for (const res of [
    new Response(JSON.stringify({ asks: [ask] }), { status: 202 }),
    new Response(JSON.stringify({ asks: [ask] }), { status: 200 }),
  ]) {
    globalThis.fetch = async () => res
    const seen = await new Promise(resolve => {
      const s = { asked: [], queued: [], errors: [], opened: 0 }
      setupApi.talk(1, { say: 'go' }, () => {}, () => {}, d => { s.errors.push(d); resolve(s) }, q => { s.queued.push(q); resolve(s) }, {
        onOpen: () => { s.opened += 1 },
        onAsked: asks => { s.asked.push(...asks); resolve(s) },
      })
    })
    assert.deepEqual(seen.asked, [ask])
    assert.deepEqual(seen.queued, [])
    assert.deepEqual(seen.errors, [])
    assert.equal(seen.opened, 0)
  }
})
