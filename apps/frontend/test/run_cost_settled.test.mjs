// The canvas run-cost line states nothing until it can state the truth.
//
// Whether a step repeats per item depends on the LIST fields its upstream skill declares,
// and the skills arrive in their own fetch after the graph. Computed against the empty
// list the builder starts with, every repeating step counted as one fixed call: the seeded
// review read "≈7 model calls" for a moment before "≈3 model calls + 4 × per item" — a
// confident wrong number, the exact thing `runCost` exists to never print.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const require = createRequire(import.meta.url)
const { build } = require('esbuild')
const UI = join(here, '../../../packages/ui/src')
const out = join(mkdtempSync(join(tmpdir(), 'run-cost-settled-')), 'bundle.cjs')

await build({
  entryPoints: [join(here, '../src/pages/DevToolsPage/WorkflowsTab/workflowShapes.ts')],
  bundle: true,
  format: 'cjs',
  platform: 'node',
  outfile: out,
  jsx: 'automatic',
  loader: { '.css': 'empty', '.svg': 'empty', '.png': 'empty' },
  logLevel: 'silent',
  define: { 'process.env.NODE_ENV': '"production"', 'import.meta.env': '{}' },
  alias: {
    '@varic/ui/icons': `${UI}/icons.ts`, '@varic/ui/theme': `${UI}/theme/system.ts`,
    '@varic/ui/color-mode': `${UI}/color-mode.tsx`, '@varic/ui': `${UI}/index.ts`,
  },
})
globalThis.window ??= {}
const { runCost } = require(out)

const node = (id, kind, cfg = {}) => ({ id, data: { kind, label: id, cfg } })
const NODES = [
  node('group', 'agent', { skills: '[1]' }),
  node('review', 'agent', { input: '{{ group.groups }}' }),
]
const EDGES = [{ id: 'e', source: 'group', target: 'review' }]
const SKILLS = [{ id: 1, returns: ['groups[]', 'name'] }]

test('skills not loaded yet: no estimate, not a guess', () => {
  assert.equal(runCost(NODES, EDGES, null), null)
})

test('skills loaded: the repeating step is reported per item', () => {
  assert.deepEqual(runCost(NODES, EDGES, SKILLS), { fixed: 1, repeating: [{ label: 'review', over: 'each groups' }] })
})
