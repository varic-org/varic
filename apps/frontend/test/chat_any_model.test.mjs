/**
 * VARIC WORKS ON ANY MODEL: the chat composer never preselects a vendor.
 *
 * Cloud chat used to send 'claude-haiku-4-5-20251001' when nothing was picked, so a workspace
 * with only OpenAI connected read "Needs your Anthropic connection." under its composer, and
 * one with nothing connected was told to connect Anthropic. Every plane now sends '' — the
 * server runs the default (the harness the project, or the workspace, chose:
 * `chat_modes.chat_default_model`), and refuses without naming a vendor when there is none.
 *
 * The server half: services/backend/devtools/tests/test_chat_any_provider.py.
 *
 * Run: npm test -w apps/frontend
 */
import { bundleTo, loadTs } from '../test-support/ts_bundle.mjs'
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const CHAT = join(here, '../src/pages/DevToolsPage/ChatTab')
const read = rel => readFileSync(join(CHAT, rel), 'utf8')
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'chat-any-model-'))
const file = join(out, 'catalog.mjs')
const P = await loadTs('../src/components/ModelPicker/catalog.ts')

const row = (id, provider, runtime) => ({ id, name: id, provider, runtime, capabilities: [] })
const MODELS = [row('haiku', 'anthropic', 'claude'), row('luna', 'openai', 'codex')]
const on = connectedProviders => ({ connectedProviders, runnableRuntimes: ['claude', 'codex'] })

test('no chat file carries a vendor model as the default', () => {
  for (const name of readdirSync(CHAT).filter(n => /\.tsx?$/.test(n))) {
    const src = read(name)
    assert.doesNotMatch(src, /claude-(haiku|sonnet|opus|fable)/, `${name} names a Claude model`)
    assert.doesNotMatch(src, /\bDEFAULT_MODEL\b/, `${name} still falls back to DEFAULT_MODEL`)
  }
})

test('with nothing picked, every plane sends model \'\' and the server decides', () => {
  assert.match(read('sendPipeline.ts'), /const sentModel = selectedModel \|\| PROJECT_DEFAULT_MODEL\n/)
  assert.match(read('Composer.tsx'), /\{ model: selectedModel, defaultModel: chatDefaultModel, noAI \}/)
  const row = read('composerModeRow.tsx')
  assert.match(row, /model: selectedModel,/)
  // A project chat offers its default row; a workspace chat opens on its harness model instead.
  assert.match(row, /inherit=\{onWorkspace \? undefined : \{/)
})

test('nothing connected: no model is preselected, and the composer asks for any AI provider', () => {
  assert.deepEqual(P.sendBlock({ model: '', defaultModel: '' }, MODELS, on([])),
    { reason: P.NOTHING_CONNECTED, provider: null, any: true, chooseAI: false })
  assert.match(read('composerBlocked.tsx'), /label: 'Connect an AI provider', run: \(\) => connect\.connectAny\(\)/)
})

test('only OpenAI connected: nothing under the composer says Anthropic', () => {
  // The server's default for this workspace is OpenAI's; '' is sent and nothing blocks it.
  assert.equal(P.sendBlock({ model: '', defaultModel: 'luna' }, MODELS, on(['openai'])), null)
  // Before it answers, nothing is blocked either — and never on a Claude model nobody picked.
  assert.equal(P.sendBlock({ model: '', defaultModel: undefined }, MODELS, on(['openai'])), null)
  for (const words of [P.NOTHING_CONNECTED, P.CONNECT_AN_AI, P.NOTHING_ANSWERS]) {
    assert.doesNotMatch(words, /Anthropic|Claude/)
  }
})
