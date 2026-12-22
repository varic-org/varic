// Settings → AI offers "Use My model" for THIS project's AI, not because some other
// harness in the account holds the server.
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
const out = join(mkdtempSync(join(tmpdir(), 'no-ai-')), 'bundle.cjs')

await build({
  stdin: {
    contents: `
      export { offersMyModel, ownHarnessOn } from '${join(here, '../src/pages/DevToolsPage/Harness/harnessDefs.ts')}'
    `,
    resolveDir: here,
    loader: 'ts',
  },
  bundle: true,
  format: 'cjs',
  platform: 'node',
  outfile: out,
  jsx: 'automatic',
  loader: { '.css': 'empty', '.svg': 'empty', '.png': 'empty' },
  logLevel: 'silent',
  define: { 'process.env.NODE_ENV': '"production"', 'import.meta.env': '{}' },
})
const { offersMyModel, ownHarnessOn } = require(out)

test('Use My model is offered while the project has a tested server and its AI is not on it', () => {
  const served = { id: 'endpoint/qwen3-16k', provider: 'endpoint', capabilities: [] }
  assert.equal(offersMyModel(undefined, undefined), false, 'no tested server')
  assert.equal(offersMyModel(served, undefined), true, 'no AI chosen')
  assert.equal(offersMyModel(served, { worker_model: 'gpt-6.1-terra' }), true, 'AI on another vendor')
  assert.equal(offersMyModel(served, { worker_model: served.id }), false, 'already on this server')
})

test('My model reuses your harness already on the model, so a retried create never adds a second', () => {
  const builtin = { id: 'balanced', is_builtin: true, worker_model: 'endpoint/qwen3-16k' }
  const other = { id: 'b', is_builtin: false, worker_model: 'gpt-6.1-terra' }
  const mine = { id: 'c', is_builtin: false, worker_model: 'endpoint/qwen3-16k' }
  assert.equal(ownHarnessOn([builtin, other], 'endpoint/qwen3-16k'), undefined, 'a built-in is not yours')
  assert.equal(ownHarnessOn([builtin, other, mine], 'endpoint/qwen3-16k'), mine)
  assert.equal(ownHarnessOn([mine], 'endpoint/llama'), undefined, 'another model is made fresh')
})
