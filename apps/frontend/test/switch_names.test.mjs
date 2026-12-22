// A form's switches carry an accessible name: the row's label sits beside the switch, not
// inside it, so Switch puts `aria-label` on its input.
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
const out = join(mkdtempSync(join(tmpdir(), 'consul-switch-')), 'bundle.cjs')

await build({
  stdin: {
    contents: `
      import { renderToStaticMarkup } from 'react-dom/server'
      import { createElement as h } from 'react'
      import { UIProvider } from '${UI}/provider'
      import { Switch } from '${UI}/components/Switch'
      export const switchHtml = props => renderToStaticMarkup(h(UIProvider, null, h(Switch, props)))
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
const { switchHtml } = createRequire(import.meta.url)(out)

test('a Switch with aria-label is a named switch: the name is on the input', () => {
  const html = switchHtml({ 'aria-label': 'Run commands', checked: false })
  const input = html.match(/<input[^>]*>/)[0]
  assert.match(input, /role="switch"/)
  assert.match(input, /aria-label="Run commands"/)
})
