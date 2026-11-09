// R577 / R579 on the surfaces that refuse with no AI chosen: the ticket board shows the
// server's own sentence and offers Choose AI, and Settings → AI offers "Use My model"
// for THIS project's AI, not because some other harness in the account holds the server.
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
      export { queueRefusal } from '${join(here, '../src/pages/DevToolsPage/TicketsTab/utils.ts')}'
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
const { queueRefusal, offersMyModel, ownHarnessOn } = require(out)
const NO_AI = 'No AI chosen for this project — pick one in Settings → AI'

test('a Run the server refused shows its sentence, with Choose AI when no AI is chosen', () => {
  assert.deepEqual(queueRefusal(NO_AI, 1), { type: 'error', message: NO_AI, harness: true })
  assert.deepEqual(queueRefusal('Connect OpenAI first.', 2), { type: 'error', message: 'Connect OpenAI first.', harness: false })
  assert.deepEqual(queueRefusal(undefined, 2), { type: 'error', message: 'Failed to queue 2 tickets' })
})

test('Use My model is offered while the project has a tested server and its AI is not on it', () => {
  const served = { id: 'endpoint/qwen3-16k', provider: 'endpoint', capabilities: [] }
  assert.equal(offersMyModel(undefined, undefined), false, 'no tested server')
  assert.equal(offersMyModel(served, undefined), true, 'no AI chosen')
  assert.equal(offersMyModel(served, { worker_model: 'gpt-5.6-terra' }), true, 'AI on another vendor')
  assert.equal(offersMyModel(served, { worker_model: served.id }), false, 'already on this server')
})

test('My model reuses your harness already on the model, so a retried create never adds a second', () => {
  const builtin = { id: 'balanced', is_builtin: true, worker_model: 'endpoint/qwen3-16k' }
  const other = { id: 'b', is_builtin: false, worker_model: 'gpt-5.6-terra' }
  const mine = { id: 'c', is_builtin: false, worker_model: 'endpoint/qwen3-16k' }
  assert.equal(ownHarnessOn([builtin, other], 'endpoint/qwen3-16k'), undefined, 'a built-in is not yours')
  assert.equal(ownHarnessOn([builtin, other, mine], 'endpoint/qwen3-16k'), mine)
  assert.equal(ownHarnessOn([mine], 'endpoint/llama'), undefined, 'another model is made fresh')
})
