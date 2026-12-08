// The setup model control, RENDERED (R732): the shared picker, named "Setup model", locked while a
// run is live with the reason it is locked — focusable and described, not a dead control. The
// real component through the real @varic/ui, rendered to markup.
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
const { build } = createRequire(import.meta.url)('esbuild')
const UI = join(here, '../../../packages/ui/src')
const SRC = join(here, '../src/pages/DevToolsPage/HowToRunTab')
const out = join(mkdtempSync(join(tmpdir(), 'setup-model-dom-')), 'bundle.cjs')

await build({
  stdin: {
    contents: `
      import { renderToStaticMarkup } from 'react-dom/server'
      import { createElement as h } from 'react'
      import { UIProvider } from '${UI}/provider'
      import { SetupModelControl } from '${SRC}/SetupModelControl'
      export const html = props => renderToStaticMarkup(h(UIProvider, null, h(SetupModelControl, props)))
    `,
    resolveDir: here,
    loader: 'tsx',
  },
  bundle: true,
  format: 'cjs',
  platform: 'node',
  outfile: out,
  jsx: 'automatic',
  loader: { '.css': 'empty', '.svg': 'empty', '.png': 'empty' },
  logLevel: 'silent',
  define: { 'process.env.NODE_ENV': '"production"', 'import.meta.env': '{}' },
  alias: { '@varic/ui/icons': `${UI}/icons.ts`, '@varic/ui': `${UI}/index.ts` },
  plugins: [{
    name: 'stub-api',
    setup(b) {
      b.onResolve({ filter: /services\/devtoolsService\/setupApi$|services\/axios$|^\.\.\/axios$|\.\/axios$/ }, a => ({ path: a.path, namespace: 'stub' }))
      b.onLoad({ filter: /.*/, namespace: 'stub' }, () => ({
        contents: 'export const setupApi = { setSetupModel: () => Promise.resolve() }; const api = { get: () => Promise.resolve({ data: {} }), post: () => Promise.resolve({ data: {} }) }; export default api; export const csrfHeaders = () => ({})',
        loader: 'js',
      }))
    },
  }],
})
const { html } = createRequire(import.meta.url)(out)

const BLOCK = {
  picked: 'claude-sonnet-4-6', connected: ['anthropic'], runnable: ['anthropic'], missing: '',
  models: [
    { id: 'claude-sonnet-4-6', name: 'Sonnet 4.6', provider: 'anthropic', runtime: 'claude' },
    { id: 'claude-opus-4-8', name: 'Opus 4.8', provider: 'anthropic', runtime: 'claude' },
  ],
}
const props = { projectId: 1, block: BLOCK, locked: false, nextRun: false, onChooseAI: () => {} }
const trigger = markup => markup.match(/<button[^>]*aria-label="Setup model[^"]*"[^>]*>/)?.[0] ?? ''

test('until the status loads it is a placeholder, not a picker', () => {
  const markup = html({ ...props, block: undefined })
  assert.equal(trigger(markup), '')
})

test('idle, it is the shared picker on a named model, and it opens', () => {
  const markup = html(props)
  const button = trigger(markup)
  assert.match(button, /aria-label="Setup model: Sonnet 4\.6 from Anthropic"/, 'names the model and its provider, never a project default')
  assert.doesNotMatch(markup, /project’s ai|Project’s AI/i)
  assert.match(button, /aria-haspopup="dialog"/)
  assert.doesNotMatch(button, /aria-disabled|disabled=""/)
})

test('a saved pick is what the trigger names', () => {
  assert.match(trigger(html({ ...props, block: { ...BLOCK, picked: 'claude-opus-4-8' } })), /Setup model: Opus 4\.8/)
})

test('locked while a run is live: focusable, aria-disabled, and described by why', () => {
  const markup = html({ ...props, locked: true })
  const button = trigger(markup)
  assert.match(button, /aria-disabled="true"/)
  assert.doesNotMatch(button, /aria-haspopup/, 'nothing to open')
  assert.doesNotMatch(button, /\sdisabled=""/, 'still focusable, so its tooltip can be reached')
  const id = button.match(/aria-describedby="([^"]+)"/)?.[1]
  assert.ok(id, 'described by its reason')
  const reason = markup.match(new RegExp(`id="${id.replace(/[:]/g, '\\:')}"[^>]*>([^<]+)<`))?.[1]
  assert.equal(reason, 'Can’t change the model while setup is running. Stop it to switch.')
})

test('a pick the catalog dropped reads as no longer available', () => {
  assert.match(trigger(html({ ...props, block: { ...BLOCK, picked: 'claude-retired-1' } })), /No longer available/)
})

test('a project with no AI and nothing picked asks for a model', () => {
  const markup = html({ ...props, block: { ...BLOCK, picked: '' } })
  assert.match(trigger(markup), /Setup model: Choose a model/)
  assert.doesNotMatch(markup, /project’s ai|Project’s AI/i)
})
