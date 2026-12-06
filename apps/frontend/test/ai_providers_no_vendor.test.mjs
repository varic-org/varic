// R585: the AI providers page favours no vendor. The cards (the one connect list,
// `components/ConnectProvider`) are alphabetical, a personal plan a scope does not offer is
// explained on its own card only, and the Integrations catalog names each vendor's models plainly.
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
const out = join(mkdtempSync(join(tmpdir(), 'ai-providers-')), 'bundle.cjs')

await build({
  stdin: {
    contents: `
      export { PROVIDERS, PROVIDER_INTEGRATIONS, awayNote, firstMethod, runsUse, scopedRows } from '${join(here, '../src/providers/registry.ts')}'
      export { CATALOG } from '${join(here, '../src/pages/DevToolsPage/IntegrationsTab/catalog/entries.ts')}'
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
const { PROVIDERS, PROVIDER_INTEGRATIONS, awayNote, firstMethod, runsUse, scopedRows, CATALOG } = require(out)

test('My model is first, then the vendors in alphabetical order, so no vendor is first by choice', () => {
  // The scope's answer arrives in the registry's order; the user's own server leads, vendors by name.
  const view = { scope: 'just_me', providers: [...PROVIDERS].reverse().map(p => ({ id: p.id, methods: p.methods.map(m => m.kind) })) }
  const names = scopedRows(view).map(r => r.def.label)
  assert.equal(names[0], 'My model')
  const vendors = names.slice(1)
  assert.deepEqual(vendors, [...vendors].sort((a, b) => a.localeCompare(b)))
  assert.deepEqual(names, ['My model', 'Claude', 'Gemini', 'OpenAI', 'OpenRouter'])
})

test('a personal plan this scope does not offer is explained on its own card, and only there', () => {
  // A cloud project or the team: no plan is offered, so the two plan providers say why.
  const keysOnly = def => def.methods.filter(m => !m.personal).map(m => m.kind)
  const noted = PROVIDERS.filter(def => awayNote(def, keysOnly(def))).map(def => def.id)
  assert.deepEqual(noted, ['anthropic', 'openai'])
  // Where the plan is offered, nothing is said.
  for (const def of PROVIDERS) assert.equal(awayNote(def, def.methods.map(m => m.kind)), '', def.id)
})

test('the Integrations catalog names each vendor by its models, none as the engine', () => {
  const blurbs = CATALOG.filter(e => PROVIDER_INTEGRATIONS.has(e.id)).map(e => e.blurb)
  assert.deepEqual(blurbs, ['Anthropic models', 'OpenAI models', 'Google models'])
  for (const e of CATALOG) assert.doesNotMatch(e.blurb, /runs (your )?agents|engine/i, e.id)
})

test('a card with nothing stored says runs use the API key, and Connect opens on the key', () => {
  const none = { plan: false, key: false }
  for (const def of PROVIDERS) {
    const keyed = def.methods.some(m => m.kind === 'api_key')
    assert.equal(runsUse(def, none), keyed ? 'API key' : '', def.id)
    assert.equal(firstMethod(def.methods.map(m => m.kind)), keyed ? 'api_key' : def.methods[0].kind, def.id)
  }
  const claude = PROVIDERS.find(p => p.id === 'anthropic')
  const both = { plan: true, key: true }
  assert.equal(runsUse(claude, both, 'api_key'), 'API key')
  assert.equal(runsUse(claude, both, 'subscription'), 'Subscription')
  assert.equal(runsUse(claude, { plan: true, key: false }), 'Subscription')
})
