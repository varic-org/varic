// A ticket card says what the run used: its cost when there is one, its turns when there are
// some. A model that reports turns and no cost (an own server) still shows its turns, alone.
//
// Pure-logic tests in the frontend's `node --test test/` convention.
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
const out = mkdtempSync(join(tmpdir(), 'ticket-usage-test-'))
const load = async (src, name) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(readFileSync(join(here, src), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}
const { usage } = await load('../src/pages/DevToolsPage/TicketsTab/utils.ts', 'utils.mjs')

const t = (extra) => ({ id: 'S1-001', status: 'done', last_cost_usd: null, last_turns: null, ...extra })

test('nothing used, nothing said', () => {
  assert.equal(usage(t({})), null)
})

test('turns without a cost show alone, with no separator before them', () => {
  assert.deepEqual(usage(t({ last_turns: 12 })), { cost: null, turns: '12 turns' })
})

test('a cost and turns read cost · turns', () => {
  assert.deepEqual(usage(t({ last_cost_usd: 0.5, last_turns: 3 })), { cost: 0.5, turns: '· 3 turns' })
})

test('a cost alone shows no turns', () => {
  assert.deepEqual(usage(t({ last_cost_usd: 0 })), { cost: 0, turns: null })
})

test('the card draws the row from the helper', () => {
  const src = readFileSync(join(here, '../src/pages/DevToolsPage/TicketsTab/TicketCard.tsx'), 'utf8')
  assert.match(src, /const used = usage\(ticket\)/)
  assert.match(src, /\{used && \(/)
  assert.doesNotMatch(src, /ticket\.last_cost_usd != null && \(/)
})
