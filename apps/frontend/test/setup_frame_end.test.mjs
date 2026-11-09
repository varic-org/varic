// Which frames END a setup stream. The orchestrator is being changed to refuse a cloud
// capture with `{"kind":"error","detail":…}`; this is the belt to that brace — an older
// refusal envelope is `{"error": "…"}` with no `kind` at all, and read as an unknown frame it
// fell through to "The connection dropped", which blames the network for a refusal.
//
// Run: node --test test/setup_frame_end.test.mjs

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'setup-frame-end-'))
const src = readFileSync(join(here, '../src/services/devtoolsService/setupFrameEnd.ts'), 'utf8')
writeFileSync(join(outDir, 'setupFrameEnd.mjs'), transformSync(src, { loader: 'ts', format: 'esm' }).code)
const { frameEnd } = await import(join(outDir, 'setupFrameEnd.mjs'))

test('a frame with `error` and no `kind` is a terminal error carrying that text', () => {
  assert.deepEqual(frameEnd({ error: 'Setup is switched off on this deployment.' }),
    { end: 'error', detail: 'Setup is switched off on this deployment.' })
})

test('a non-string `error` still ends the stream rather than becoming a dropped connection', () => {
  const r = frameEnd({ error: { code: 403 } })
  assert.equal(r.end, 'error')
  assert.ok(r.detail.length > 0)
})

test('the kinded frames are unchanged', () => {
  assert.deepEqual(frameEnd({ kind: 'error', detail: 'x' }), { end: 'error', detail: 'x' })
  assert.deepEqual(frameEnd({ kind: 'error' }), { end: 'error', detail: 'Setup stopped.' })
  assert.deepEqual(frameEnd({ kind: 'done' }), { end: 'done' })
  assert.deepEqual(frameEnd({ kind: 'event', event: 'still_working' }), { end: 'none' })
  // A kinded frame that also happens to carry `error` is whatever its kind says.
  assert.deepEqual(frameEnd({ kind: 'event', error: 'ignored' }), { end: 'none' })
})
