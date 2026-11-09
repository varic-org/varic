// The room bar's AI chips name the vendors the project's harness runs on, and no others
// (providerHealth.ts): a Claude-only project shows no "OpenAI key" chip.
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
const file = join(mkdtempSync(join(tmpdir(), 'provider-health-test-')), 'providerHealth.mjs')
writeFileSync(file, transformSync(
  readFileSync(join(here, '../src/pages/DevToolsPage/providerHealth.ts'), 'utf8'), { loader: 'ts', format: 'esm' },
).code)
const { NO_AI, chipLabel, chipOpens, keyChips, showsClaude } = await import(file)
const label = (v) => ({ openai: 'OpenAI', google: 'Gemini' })[v] ?? v

test('a Claude-only project: Claude chip, no OpenAI chip', () => {
  assert.equal(showsClaude(['anthropic']), true)
  assert.deepEqual(keyChips(['anthropic'], []), [])
})

test('a ChatGPT project: the OpenAI chip, amber until its key is held, and no Claude chip', () => {
  assert.equal(showsClaude(['openai']), false)
  assert.deepEqual(keyChips(['openai'], []), [{ vendor: 'openai', ok: false }])
  assert.deepEqual(keyChips(['openai'], ['openai']), [{ vendor: 'openai', ok: true }])
})

test('a mixed crew needs every vendor it names', () => {
  assert.equal(showsClaude(['anthropic', 'openai']), true)
  assert.deepEqual(keyChips(['anthropic', 'openai'], ['openai']), [{ vendor: 'openai', ok: true }])
})

test('a project on its own server: a "Your server" chip, green only once tested, and no Claude', () => {
  assert.equal(showsClaude(['endpoint']), false)
  assert.deepEqual(keyChips(['endpoint'], []), [{ vendor: 'endpoint', ok: false }])
  assert.deepEqual(keyChips(['endpoint'], [], true), [{ vendor: 'endpoint', ok: true }])
  assert.equal(chipLabel('endpoint', label), 'Your server')
  assert.equal(chipLabel('openai', label), 'OpenAI key')
})

test('no AI selected: no Claude chip, and the strip says so', () => {
  assert.equal(showsClaude([]), false)
  assert.deepEqual(keyChips([], ['openai']), [])
  assert.equal(NO_AI, 'No AI selected')
})

test('each chip opens where its fix lives: no AI → Harness, never AI providers', () => {
  assert.equal(chipOpens(null), 'harness')
  assert.equal(chipOpens('endpoint'), 'models')
  assert.equal(chipOpens('openai'), 'providers')
  assert.equal(chipOpens('anthropic'), 'providers')
})
