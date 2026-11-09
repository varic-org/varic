// The Auto / Manual control, RENDERED (R439): a mode is a radio group to assistive tech, not a
// tab list, on this Mac and on a box alike. This is the real component
// through the real @varic/ui, rendered to markup — not a source assertion.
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
const out = join(mkdtempSync(join(tmpdir(), 'setup-autonomy-dom-')), 'bundle.cjs')

await build({
  stdin: {
    contents: `
      import { renderToStaticMarkup } from 'react-dom/server'
      import { createElement as h } from 'react'
      import { UIProvider } from '${UI}/provider'
      import { SetupAutonomyControl } from '${SRC}/SetupAutonomyControl'
      export const html = props => renderToStaticMarkup(h(UIProvider, null, h(SetupAutonomyControl, props)))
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
  define: { 'process.env.NODE_ENV': '"production"' },
  // The worktree's own @varic/ui, and no network: the control's save is not under test here.
  alias: { '@varic/ui/icons': `${UI}/icons.ts`, '@varic/ui': `${UI}/index.ts` },
  plugins: [{
    name: 'stub-setup-api',
    setup(b) {
      b.onResolve({ filter: /services\/devtoolsService\/setupApi$/ }, () => ({ path: 'setupApi', namespace: 'stub' }))
      b.onLoad({ filter: /.*/, namespace: 'stub' }, () => ({
        contents: 'export const setupApi = { setAutonomy: () => Promise.resolve() }', loader: 'js',
      }))
    },
  }],
})
const { html } = createRequire(import.meta.url)(out)

test('on this Mac the mode is a labelled radio group of Manual and Auto, Manual checked', () => {
  const markup = html({ projectId: 1, isLocal: true, value: 'manual', loading: false })
  assert.match(markup, /role="radiogroup"[^>]*aria-label="How much setup asks"|aria-label="How much setup asks"[^>]*role="radiogroup"/)
  assert.doesNotMatch(markup, /role="tablist"|role="tab"/)
  const radios = [...markup.matchAll(/<button[^>]*role="radio"[^>]*>/g)].map(m => m[0])
  assert.equal(radios.length, 2)
  assert.match(radios[0], /aria-checked="true"/)
  assert.match(radios[1], /aria-checked="false"/)
  assert.match(markup, />Manual</)
  assert.match(markup, />Auto</)
})

test('while the stored mode loads the control is disabled, not switchable', () => {
  const markup = html({ projectId: 1, isLocal: true, value: 'auto', loading: true })
  assert.equal([...markup.matchAll(/<button[^>]*role="radio"[^>]*disabled/g)].length, 2)
})

test('on a box it is the same radio group, not a sentence in its place', () => {
  const markup = html({ projectId: 1, isLocal: false, value: 'auto', loading: false })
  const radios = [...markup.matchAll(/<button[^>]*role="radio"[^>]*>/g)].map(m => m[0])
  assert.equal(radios.length, 2)
  assert.match(radios[1], /aria-checked="true"/)
  assert.doesNotMatch(markup, /Runs without asking on its box/)
})
