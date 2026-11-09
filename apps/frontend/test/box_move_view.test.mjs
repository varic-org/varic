// Settings › Box during and after a move (real-box e2e #2, BUGS3 3 + 6). The move is DONE once
// the project has switched; cleaning the old box's copy is a note beside it, never a step the
// page spins on — the old box may be offline for good.
//
// Run: node --test test/box_move_view.test.mjs

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'box-move-view-'))
const src = readFileSync(join(here, '../src/pages/DevToolsPage/SettingsTab/boxMoveView.ts'), 'utf8')
writeFileSync(join(outDir, 'boxMoveView.mjs'), transformSync(src, { loader: 'ts', format: 'esm' }).code)
const V = await import(join(outDir, 'boxMoveView.mjs'))

const status = (over = {}) => ({
  box: null, boxes: [], state: 'idle', target_box_id: null, reason: '', can_move: true, cleanup: null, ...over,
})
const cleanup = (over = {}) => ({ box_id: 3, box_name: 'hetzner', state: 'queued', online: false, note: '', ...over })

test('copying is the only state that holds the page as "moving"', () => {
  assert.equal(V.moveView(status({ state: 'cloning', target_box_id: 3 })).moving, true)
  for (const state of ['idle', 'failed']) assert.equal(V.moveView(status({ state })).moving, false)
})

test('an offline old box is a note with a Remove box action, and the move is done', () => {
  const v = V.moveView(status({ cleanup: cleanup() }))
  assert.equal(v.moving, false)
  assert.equal(v.cleanup.text, 'hetzner is offline. Its copy of the code is removed when it reconnects.')
  assert.deepEqual(v.cleanup.removable, { id: 3, name: 'hetzner' })
})

test('an online old box removing its copy is a quiet note, nothing to remove', () => {
  const v = V.moveView(status({ cleanup: cleanup({ online: true, state: 'running' }) }))
  assert.equal(v.cleanup.text, 'Removing the copy on hetzner…')
  assert.equal(v.cleanup.removable, null)
})

test('the server’s note is shown as it is', () => {
  const note = 'hetzner is offline, so its copy of acme is removed when it reconnects.'
  assert.equal(V.moveView(status({ cleanup: cleanup({ note }) })).cleanup.text, note)
})

test('a box that is already gone cannot be removed again', () => {
  assert.equal(V.moveView(status({ cleanup: cleanup({ box_id: null, state: 'failed' }) })).cleanup.removable, null)
})

test('no cleanup, no note', () => {
  assert.equal(V.moveView(status()).cleanup, null)
  assert.equal(V.moveView(status({ state: 'failed', reason: 'x' })).cleanup, null)
})

// Real-box e2e #3 (B1): a move queued on an offline box had no way out but removing the box.
test('a move that has not landed can be cancelled by whoever may move the project', () => {
  assert.equal(V.moveView(status({ state: 'cloning', target_box_id: 3 })).cancellable, true)
  assert.equal(V.moveView(status({ state: 'cloning', target_box_id: 3, can_move: false })).cancellable, false)
  for (const state of ['idle', 'failed']) assert.equal(V.moveView(status({ state })).cancellable, false)
})
