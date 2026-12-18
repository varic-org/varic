// R865: a verified setup closes itself. Once it is over, nothing on the dock asks the person for
// anything: no "End session", no model hint, and the box only offers more work.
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
const out = join(mkdtempSync(join(tmpdir(), 'setup-done-dom-')), 'bundle.cjs')

await build({
  stdin: {
    contents: `
      import { renderToStaticMarkup } from 'react-dom/server'
      import { createElement as h } from 'react'
      import { UIProvider } from '${UI}/provider'
      import { SetupDock } from '${SRC}/SetupDock'
      import { emptyThread } from '${SRC}/setupThread'
      export const thread = emptyThread
      export const html = props => renderToStaticMarkup(h(UIProvider, null, h(SetupDock, props)))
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
const { html, thread } = createRequire(import.meta.url)(out)

const noop = () => {}
const base = {
  status: null, recipe: null, loading: false, elapsedS: 0, canStop: true,
  stopping: false, chooser: false, placeholder: '', draft: '', onDraft: noop, focusKey: 0,
  needsModel: null, onConnectModel: noop, onSend: noop, onCapture: noop, onReplay: noop, onStop: noop,
}

test('verified, saving the result: no End session and no hint', () => {
  const page = html({ ...base, running: true, thread: { ...thread(), phase: 'done', verified: true } })
  assert.match(page, /Done\. Saving the result…/)
  assert.match(page, /role="status" aria-label="Saving the result"/)
  assert.doesNotMatch(page, /End session/)
  assert.doesNotMatch(page, /multi-step job/)
})

test('verified and closed: no End session and no hint', () => {
  const page = html({ ...base, running: false, thread: { ...thread(), phase: 'paused', verified: true } })
  assert.doesNotMatch(page, /End session/)
  assert.doesNotMatch(page, /multi-step job/)
})

test('not finished, its move: End session stays', () => {
  const page = html({ ...base, running: true, thread: { ...thread(), phase: 'done', verified: false } })
  assert.match(page, /End session/)
})
