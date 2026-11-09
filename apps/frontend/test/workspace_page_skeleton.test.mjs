// A workspace page whose workspace is still being read draws a loading skeleton, never an
// empty content area (Agents → Skills / Integrations used to blank for a frame or two).
// Real components through the real @varic/ui; first render = before any fetch resolves.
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
const { build } = createRequire(import.meta.url)('esbuild')
const UI = join(here, '../../../packages/ui/src')
const PAGES = join(here, '../src/pages/DevToolsPage')
const out = join(mkdtempSync(join(tmpdir(), 'page-skeleton-')), 'bundle.cjs')

await build({
  stdin: {
    contents: `
      import { renderToStaticMarkup } from 'react-dom/server'
      import { createElement as h } from 'react'
      import { UIProvider } from '${UI}/provider'
      import SkillsTab from '${PAGES}/SkillsTab'
      export const skills = () => renderToStaticMarkup(h(UIProvider, null, h(SkillsTab)))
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
  alias: { '@varic/ui/icons': `${UI}/icons.ts`, '@varic/ui/color-mode': `${UI}/color-mode.tsx`, '@varic/ui/theme': `${UI}/theme/system.ts`, '@varic/ui': `${UI}/index.ts` },
})
globalThis.window ??= { location: { origin: 'http://localhost', href: 'http://localhost/' } }
const pages = createRequire(import.meta.url)(out)

test('skills: a named loading skeleton while the workspace is read', () => {
  const markup = pages.skills()
  assert.match(markup, /role="status" aria-label="Loading" aria-busy="true"/)
  assert.ok((markup.match(/animation:pulse/g) || []).length >= 2, 'a skeleton, not a blank box')
})

test('integrations: the same skeleton while its scope is unknown, never null', () => {
  const src = readFileSync(join(PAGES, 'IntegrationsTab/index.tsx'), 'utf8')
  assert.match(src, /if \(!scope\) return <PageSkeleton \/>/)
})
