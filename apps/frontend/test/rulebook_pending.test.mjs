// The rulebook tab told two live projects a lie for two days: "⟳ Rescanning…" beside
// "Click 'Generate again' to scan" with that button DISABLED. Nothing was scanning, and the
// button the sentence named could not be pressed. Both halves came from one collapse —
// `pending` read as `scanning`.
//
// This is the pure decision behind the pixels: which chip, which tone, which body sentence,
// and whether the button can be pressed. The invariant the whole file exists for is the last
// test: no state may print a sentence naming a button it has also disabled.
//
// Run: node --test test/rulebook_pending.test.mjs

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'rulebook-state-'))
const src = readFileSync(join(here, '../src/pages/DevToolsPage/rulebookState.ts'), 'utf8')
writeFileSync(join(outDir, 'rulebookState.mjs'), transformSync(src, { loader: 'ts', format: 'esm' }).code)
const { rulebookView, rulesCounter } = await import(join(outDir, 'rulebookState.mjs'))

// Projects 45 and 47 on prod: cloud, rulebook on, no runner token row ever created.
const unreachable = {
  scan_state: 'pending',
  scan_status: 'No runner has ever connected to this project',
  pending_stale: false,
}

test('pending with a reason and not yet stale: the reason shows, nothing spins, the button is dead', () => {
  const v = rulebookView(unreachable, false)
  assert.equal(v.chip, 'No runner has ever connected to this project')
  assert.equal(v.showSpinner, false)
  assert.equal(v.canRescan, false)
  assert.equal(v.chipTone, 'muted')
})

test('the chip is the server sentence verbatim — the browser never writes the reason', () => {
  for (const status of ['Queued', 'Waiting for GitHub access', 'Waiting for an AI provider']) {
    assert.equal(rulebookView({ scan_state: 'pending', scan_status: status }, false).chip, status)
  }
})

test('pending and STALE: the button is the escape, and it is enabled', () => {
  const v = rulebookView({ ...unreachable, pending_stale: true }, false)
  assert.equal(v.canRescan, true)
  assert.equal(v.showSpinner, false)
  assert.equal(v.chip, unreachable.scan_status)
})

test('genuinely scanning: spinner, accent, button disabled', () => {
  const v = rulebookView({ scan_state: 'scanning', scan_status: 'Generating codebase rulebook…' }, false)
  assert.equal(v.showSpinner, true)
  assert.equal(v.chipTone, 'accent')
  assert.equal(v.canRescan, false)
})

test('a rescan we just posted spins even before the server row catches up', () => {
  const v = rulebookView(unreachable, true)
  assert.equal(v.showSpinner, true)
  assert.equal(v.canRescan, false)
})

test('ready: no claim that work is happening, and the button works', () => {
  const v = rulebookView({ scan_state: 'ready', scan_status: 'Generation complete' }, false)
  assert.equal(v.showSpinner, false)
  assert.equal(v.canRescan, true)
  assert.equal(v.chipTone, 'muted')
})

test('failed: the button works so the user can retry', () => {
  const v = rulebookView({ scan_state: 'failed', scan_status: 'Generation failed: no credentials' }, false)
  assert.equal(v.canRescan, true)
  assert.equal(v.showSpinner, false)
})

test('a payload with no status at all renders no chip rather than an empty one', () => {
  assert.equal(rulebookView({ scan_state: 'ready' }, false).chip, '')
  assert.equal(rulebookView({}, false).chip, '')
  assert.equal(rulebookView(null, false).canRescan, false)
})

test('THE BUG: no state names a button it has disabled', () => {
  const rows = [
    unreachable,
    { ...unreachable, pending_stale: true },
    { scan_state: 'pending', scan_status: 'Queued' },
    { scan_state: 'scanning', scan_status: 'Generating codebase rulebook…' },
    { scan_state: 'ready', scan_status: 'Generation complete' },
    { scan_state: 'failed', scan_status: 'Generation failed: x' },
    { scan_state: 'none' },
    {},
  ]
  for (const row of rows) {
    for (const rescanning of [false, true]) {
      const v = rulebookView(row, rescanning)
      if (v.body.includes('Rescan')) {
        assert.equal(v.canRescan, true, `body names the button but it is disabled: ${JSON.stringify(row)} rescanning=${rescanning}`)
      }
      assert.ok(v.body.length > 0, 'every state says something')
      // A spinner is a claim that work is in flight. Only two things are.
      if (v.showSpinner) {
        assert.ok(rescanning || row.scan_state === 'scanning', 'spinner spun on nothing')
      }
    }
  }
})

test('the counter shows the size against the limit and says when it is over', () => {
  assert.deepEqual(rulesCounter('- a', 6000), { label: '3 / 6,000 characters', over: false })
  assert.equal(rulesCounter('x'.repeat(6001), 6000).over, true)
  assert.deepEqual(rulesCounter('- a', 0), { label: '', over: false })
})
