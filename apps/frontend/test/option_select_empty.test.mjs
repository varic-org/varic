// An option whose value is '' is a real choice ("Works on: None", "Runs on: Workspace default"),
// not "unset": OptionSelect shows it chosen, never as the placeholder (muted, `data-placeholder-shown`,
// nothing selected in the list). A value no row carries still shows the placeholder. Real component
// through the real @varic/ui, rendered to markup.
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
const out = join(mkdtempSync(join(tmpdir(), 'option-select-')), 'bundle.cjs')

await build({
  stdin: {
    contents: `
      import { renderToStaticMarkup } from 'react-dom/server'
      import { createElement as h } from 'react'
      import { UIProvider } from '${UI}/provider'
      import { OptionSelect } from '${UI}/components/OptionSelect'
      export const render = props => renderToStaticMarkup(h(UIProvider, null, h(OptionSelect, { 'aria-label': 'Project', ...props })))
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
const { render } = createRequire(import.meta.url)(out)
const items = [{ value: '', label: 'None' }, { value: '4', label: 'Shop' }]
// The trigger button's own tag and its text, without the emitted <style> blocks.
const trigger = (markup) => {
  const button = markup.slice(markup.indexOf('<button'), markup.indexOf('</button>'))
  return button.replace(/<style[^>]*>[^<]*<\/style>/g, '')
}
const PLACEHOLDER = /data-placeholder-shown/

test("value '' with a row for '' shows that row, not the placeholder", () => {
  const t = trigger(render({ items, value: '' }))
  assert.match(t, />None</)
  assert.doesNotMatch(t, PLACEHOLDER)
  assert.doesNotMatch(t, /Choose one/)
})

test('a value no row carries, or none, shows the placeholder', () => {
  for (const value of [undefined, '9']) assert.match(trigger(render({ items, value })), /data-placeholder-shown[^]*Choose one/)
  assert.match(trigger(render({ items: items.slice(1), value: '' })), /data-placeholder-shown[^]*Choose one/)
  const shop = trigger(render({ items, value: '4' }))
  assert.match(shop, />Shop</)
  assert.doesNotMatch(shop, PLACEHOLDER)
})
