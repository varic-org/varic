// A trial server (`install.sh --trial`) serves plain HTTP on its IP. The web image's
// /config.js says `trial: true` there (infra/nginx/entrypoint.d/40-varic-site.sh), and the app
// then says "not secure" on every page, signed in or not, with no way to dismiss it.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = join(mkdtempSync(join(tmpdir(), 'trial-banner-test-')), 'runnerStatus.mjs')
const define = { 'import.meta.env.VITE_VARIC_WEB_OPERATOR': 'undefined' }
writeFileSync(out, transformSync(readFileSync(join(here, '../src/utils/runnerStatus.ts'), 'utf8'), { loader: 'ts', format: 'esm', define }).code)
const { isTrialServer } = await import(out)

const read = (p) => readFileSync(join(here, p), 'utf8')

const withWindow = (props, fn) => {
  const had = 'window' in globalThis
  const prev = globalThis.window
  globalThis.window = props
  try { return fn() } finally { if (had) globalThis.window = prev; else delete globalThis.window }
}

test('only config.js saying trial: true makes a trial server', () => {
  assert.equal(withWindow({ __VARIC_CONFIG__: { webOperator: true, trial: true } }, isTrialServer), true)
  for (const cfg of [undefined, {}, { webOperator: true }, { trial: false }, { trial: 'true' }, { trial: 1 }]) {
    assert.equal(withWindow({ __VARIC_CONFIG__: cfg }, isTrialServer), false, JSON.stringify(cfg))
  }
  assert.equal(isTrialServer(), false, 'no window: not a trial')
})

test('the banner says not secure and how to fix it, from @varic/ui only', () => {
  const src = read('../src/components/TrialBanner.tsx')
  assert.match(src, /Trial mode: this server is not secure \(HTTP\)\./)
  assert.match(src, /Add a domain:/)
  assert.match(src, /sudo varic set-domain --domain D --email E/)
  assert.match(src, /if \(!isTrialServer\(\)\) return null/)
  assert.doesNotMatch(src, /@chakra-ui\/react/)
  const imports = [...src.matchAll(/from '([^']+)'/g)].map((m) => m[1])
  assert.deepEqual(imports, ['@varic/ui', '@varic/ui/icons', '../utils/runnerStatus'])
})

test('the banner cannot be dismissed', () => {
  const src = read('../src/components/TrialBanner.tsx')
  for (const way of [/Button/, /onClick/, /onDismiss/, /onClose/, /useState/, /localStorage/, /sessionStorage/]) {
    assert.doesNotMatch(src, way, String(way))
  }
})

test('it is mounted once, outside the routes, so every page (login too) shows it', () => {
  const app = read('../src/App.tsx')
  assert.equal(app.match(/<TrialBanner \/>/g)?.length, 1)
  assert.ok(app.indexOf('<TrialBanner />') > app.indexOf('</Routes>'), 'after </Routes>, not inside a gated route')
})

test('it sits in the header\'s empty middle, never over the rail\'s bottom buttons', () => {
  const src = read('../src/components/TrialBanner.tsx')
  assert.match(src, /position="fixed" top="6px" left="50%" transform="translateX\(-50%\)"/)
  assert.doesNotMatch(src, /bottom="/, 'a bottom-left banner covered Workers and Settings on the rail')
})
