// Nothing in the UI picks a vendor the person did not pick. Varic works with whatever model
// the project selects; Claude is one provider. A fresh workspace's chat opened on Claude
// Haiku, a new workflow agent step on Opus, and the picker's landing row preferred
// Anthropic — each a vendor nobody chose.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const require = createRequire(import.meta.url)
const { build } = require('esbuild')
const UI = join(here, '../../../packages/ui/src')
const read = rel => readFileSync(join(here, rel), 'utf8')
const out = join(mkdtempSync(join(tmpdir(), 'any-model-defaults-')), 'bundle.cjs')

await build({
  stdin: {
    contents: `
      export { defaultModel } from '${join(here, '../src/components/ModelPicker/catalog.ts')}'
      export { TIER_PRESETS, LAST_DITCH_MODEL, resolveModelId, modelLabel } from '${join(here, '../src/pages/DevToolsPage/WorkflowsTab/inspectorMeta.tsx')}'
      export { setupNeeded, setupBlocker } from '${join(here, '../src/pages/DevToolsPage/AgentsLocalTab/AgentSetup.tsx')}'
      export { providerTitle } from '${join(here, '../src/pages/DevToolsPage/AgentsLocalTab/GetAgentsRunning.tsx')}'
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
  alias: {
    '@varic/ui/icons': `${UI}/icons.ts`, '@varic/ui/theme': `${UI}/theme/system.ts`,
    '@varic/ui/color-mode': `${UI}/color-mode.tsx`, '@varic/ui': `${UI}/index.ts`,
  },
})
// The service layer reads `window` at import (the API base); the page code under test never does.
globalThis.window ??= {}
const M = require(out)

const row = (id, provider) => ({ id, name: id, provider, runtime: 'claude', capabilities: [] })
const MODELS = [row('haiku', 'anthropic'), row('luna', 'openai'), row('flash', 'google')]

test('the picker lands on no model when nothing is connected', () => {
  assert.equal(M.defaultModel(MODELS, []), undefined)
  assert.equal(M.defaultModel(MODELS), undefined)
})

test('the picker lands on the first connected provider in the order given, whichever vendor', () => {
  assert.equal(M.defaultModel(MODELS, ['openai', 'anthropic']), 'luna')
  assert.equal(M.defaultModel(MODELS, ['google']), 'flash')
  assert.equal(M.defaultModel(MODELS, ['openrouter', 'google', 'anthropic']), 'flash')
})

test('chat names no concrete model when the person picked none, on either plane', () => {
  const modes = read('../src/pages/DevToolsPage/ChatTab/modes.ts')
  assert.doesNotMatch(modes, /export const (DEFAULT_MODEL|MODEL_OPTIONS)\b/)
  for (const rel of ['modes.ts', 'sendPipeline.ts', 'Composer.tsx', 'composerModeRow.tsx', 'shell.tsx', 'chatState.ts']) {
    const src = read(`../src/pages/DevToolsPage/ChatTab/${rel}`)
    assert.doesNotMatch(src, /'claude-[a-z]/, `${rel} names a Claude model`)
    assert.doesNotMatch(src, /\bDEFAULT_MODEL\b/, `${rel} still reads a vendor fallback`)
  }
  assert.match(read('../src/pages/DevToolsPage/ChatTab/sendPipeline.ts'), /const sentModel = selectedModel\n/)
})

test('the composer offers no "Project default" row on either plane: the scope\'s model is a pick of its own', () => {
  const row = read('../src/pages/DevToolsPage/ChatTab/composerModeRow.tsx')
  assert.doesNotMatch(row, /inherit=|Project default/)
  assert.match(read('../src/pages/DevToolsPage/ChatTab/modelState.ts'),
    /else if \(chatDefaultModel && runs\(chatDefaultModel\)\) setSelectedModel\(chatDefaultModel\)/)
})

test('a workflow agent step offers three tiers of the project\'s model, readably', () => {
  assert.deepEqual(M.TIER_PRESETS.map(t => [t.value, t.label]), [
    ['tier:cheap', 'Fast'],
    ['tier:mid', 'Balanced'],
    ['tier:best', 'Most capable'],
  ])
  const forms = read('../src/pages/DevToolsPage/WorkflowsTab/formsAgent.tsx')
  assert.match(forms, /presets=\{TIER_PRESETS\}/)
  assert.doesNotMatch(forms, /Anthropic/)
})

test('a tier token is kept as stored and labelled, never swapped for a catalog row', () => {
  const models = [{ id: 'claude-haiku', name: 'Haiku', aliases: ['haiku'] }]
  for (const t of M.TIER_PRESETS) {
    assert.equal(M.resolveModelId(models, t.value), t.value)
    assert.equal(M.modelLabel(models, t.value), t.label)
  }
  assert.equal(M.resolveModelId(models, 'haiku'), 'claude-haiku')
})

test('a step opened with no registry answer falls back to the fast tier, not a vendor', () => {
  assert.equal(M.LAST_DITCH_MODEL, 'tier:cheap')
  assert.doesNotMatch(read('../src/pages/DevToolsPage/WorkflowsTab/inspectorState.ts'), /'opus'/)
})

test('an agent on the project’s own server asks for the server, on the Models page', () => {
  const agent = { provider: 'endpoint', project_id: 1 }
  const s = M.setupNeeded(agent, [], null)
  assert.equal(M.setupBlocker(s), 'Connect your server on the Models page to message this agent')
})

test('an agent with no provider and nothing connected names no vendor', () => {
  const s = M.setupNeeded({ provider: '', project_id: 1 }, [], null)
  assert.equal(M.setupBlocker(s), 'Sign in to an AI provider to message this agent')
  assert.equal(M.setupBlocker(s, true), 'Sign in to an AI provider to keep building')
  assert.equal(M.setupBlocker({ kind: 'choose' }, true), 'Pick a provider to keep building')
  assert.equal(M.setupBlocker(M.setupNeeded({ provider: 'openai', project_id: 1 }, [], null)),
    'Sign in to OpenAI to message this agent')
})

test('an agent with no provider is checked against the default, never the first login listed', () => {
  // R636: `agents_login.available` lists the server first; the default is marked, not ordered.
  const claude = { id: 'anthropic', label: 'Anthropic', harness: 'claude' }
  const gpt = { id: 'openai', label: 'OpenAI', harness: 'codex' }
  const health = { harnesses: { claude: { installed: false }, codex: { installed: true } } }
  assert.equal(M.setupNeeded({ provider: '', project_id: 1 }, [claude, { ...gpt, default: true }], health), null)
  // Logins exist but none is the default (the default model is on a gateway the agent will not
  // follow by itself): the truth is "pick a provider", never "no login".
  assert.deepEqual(M.setupNeeded({ provider: '', project_id: 1 }, [claude, gpt], health), { kind: 'choose' })
  assert.equal(M.setupBlocker({ kind: 'choose' }), 'Pick a provider for this agent to message it')
})

test('the get-running card names the default, else counts the logins', () => {
  const claude = { id: 'anthropic', label: 'Anthropic · Only me', harness: 'claude' }
  const gpt = { id: 'openai', label: 'OpenAI · Team', harness: 'codex' }
  assert.equal(M.providerTitle([claude, gpt], undefined), '2 AIs connected')
  assert.equal(M.providerTitle([claude, gpt], gpt), 'AI provider · OpenAI · Team')
  assert.equal(M.providerTitle([], undefined), 'Connect an AI provider')
  assert.doesNotMatch(read('../src/pages/DevToolsPage/AgentsLocalTab/GetAgentsRunning.tsx'), /const provider = providers\[0\]/)
})

test('creating an agent preselects no vendor', () => {
  // A workspace key is added in the one connect list (`components/ConnectProvider`), which
  // stages nothing until a card is chosen.
  const form = read('../src/pages/DevToolsPage/AgentsLocalTab/Inspector/ModelSection.tsx')
  assert.doesNotMatch(form, /: ps\[0\]\?\.id \?\? ''/)
})
