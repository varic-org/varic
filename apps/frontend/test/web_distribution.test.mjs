// The desktop-only pivot: the cloud web build signs you in and hands you the app, and
// nothing else. This pins WHERE the two artifacts live. The host-fact that decides who gets
// sent to them (isDistributionOnlyHost) is tested beside its siblings in host_mode.test.mjs.
//
// The route policy itself is deliberately NOT tested here: it lives in App.tsx's nesting,
// and a second copy of "which paths survive" in a test would be a spelling that can
// disagree with the one that ships.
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
const out = mkdtempSync(join(tmpdir(), 'web-distribution-test-'))

const load = async (src, name) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(readFileSync(join(here, src), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const { desktopDownloadUrl, extensionInstallUrl } =
  await load('../src/utils/webDistribution.ts', 'webDistribution.mjs')

// node --test has no `window`; install a minimal browser-shaped one per case.
const withWindow = (props, fn) => {
  const had = 'window' in globalThis
  const prev = globalThis.window
  globalThis.window = props
  try { return fn() } finally { if (had) globalThis.window = prev; else delete globalThis.window }
}

const ORIGIN = { location: { origin: 'https://uat.varic.ai' } }

// ─── where the artifacts live ───────────────────────────────────────────────────

test('the desktop download is derived from the origin, never a baked hostname', () => {
  // Both public vhosts serve /desktop/ from one directory, so the origin is always right
  // and app.varic.ai needs no second edit the day it is deployed.
  withWindow({ ...ORIGIN }, () => {
    assert.equal(desktopDownloadUrl(), 'https://uat.varic.ai/desktop/')
  })
  withWindow({ location: { origin: 'https://app.varic.ai' } }, () => {
    assert.equal(desktopDownloadUrl(), 'https://app.varic.ai/desktop/')
  })
})

test('the extension installs from the Chrome Web Store, the same listing on every host', () => {
  // One public build asks for its server on first run (R730), so no host has its own.
  withWindow({ ...ORIGIN }, () => assert.equal(extensionInstallUrl(), 'https://chromewebstore.google.com/detail/varic/lgamjmbijfooiplaeehjaekhjfcaeiid'))
  withWindow({ location: { origin: 'https://app.varic.ai' } }, () =>
    assert.equal(extensionInstallUrl(), 'https://chromewebstore.google.com/detail/varic/lgamjmbijfooiplaeehjaekhjfcaeiid'),
  )
})
