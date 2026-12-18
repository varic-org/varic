// The setup dock's one hint beside the model choice, RENDERED: said while the model can be
// changed, never while a run works or while there is no AI to run. Vendor-neutral copy.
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
const out = join(mkdtempSync(join(tmpdir(), 'setup-hint-dom-')), 'bundle.cjs')

await build({
  stdin: {
    contents: `
      import { renderToStaticMarkup } from 'react-dom/server'
      import { createElement as h } from 'react'
      import { UIProvider } from '${UI}/provider'
      import { SetupDock } from '${SRC}/SetupDock'
      import { emptyThread } from '${SRC}/setupThread'
      export { MODEL_HINT } from '${SRC}/setupLive'
      export const html = props => renderToStaticMarkup(h(UIProvider, null, h(SetupDock, { thread: emptyThread(), ...props })))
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
})
const { html, MODEL_HINT } = createRequire(import.meta.url)(out)

const noop = () => {}
const props = {
  status: null, recipe: null, loading: false, running: false, elapsedS: 0, canStop: true,
  stopping: false, chooser: false, placeholder: '', draft: '', onDraft: noop, focusKey: 0,
  needsModel: null, onConnectModel: noop, onSend: noop, onCapture: noop, onReplay: noop, onStop: noop,
}

test('idle, the dock says what kind of job setup is, naming no vendor or model', () => {
  assert.match(html(props), /Setup is a long, multi-step job; more capable models finish it more reliably\./)
  assert.doesNotMatch(MODEL_HINT, /claude|gpt|gemini|kimi|opus|sonnet|anthropic|openai|default/i)
})

test('not said while a run works, while it stops, or with no AI to run', () => {
  for (const over of [{ running: true }, { stopping: true }, { needsModel: { line: 'Connect an AI' } }, { canStop: false }]) {
    assert.doesNotMatch(html({ ...props, ...over }), /multi-step job/, JSON.stringify(over))
  }
})
