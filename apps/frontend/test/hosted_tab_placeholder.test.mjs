// While a team page (Skills, Integrations, Models, Boxes, Settings) is opening in the desktop
// app's cloud view, the page underneath is what shows: a skeleton of a page in the app's own
// colours, never an empty content area. Real component through the real @varic/ui.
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
const SRC = join(here, '../src/pages/DevToolsPage/HostedTab.tsx')
const out = join(mkdtempSync(join(tmpdir(), 'hosted-tab-')), 'bundle.cjs')

await build({
  stdin: {
    contents: `
      import { renderToStaticMarkup } from 'react-dom/server'
      import { createElement as h } from 'react'
      import { UIProvider } from '${UI}/provider'
      import HostedTab from '${SRC}'
      export const opening = path => renderToStaticMarkup(h(UIProvider, null, h(HostedTab, { path })))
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
  alias: { '@varic/ui/icons': `${UI}/icons.ts`, '@varic/ui': `${UI}/index.ts` },
})
const { opening } = createRequire(import.meta.url)(out)

test('opening: a busy skeleton fills the content area, not nothing', () => {
  const markup = opening('/devtools?tab=skills')
  const busy = markup.slice(markup.indexOf('aria-busy="true"'))
  assert.notEqual(markup.indexOf('aria-busy="true"'), -1, 'something is drawn while it opens')
  assert.ok((busy.match(/animation:pulse/g) || []).length >= 2, 'a skeleton, in the app\'s own colours')
  assert.doesNotMatch(markup, /Needs your Varic server/)
})
