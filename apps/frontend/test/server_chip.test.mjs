// The desktop title bar names the Varic server the app talks to and that server's version
// (components/ServerChip.tsx, utils/serverLabel.ts): "varic.acme.com · v1.5.2", "… · offline",
// the name alone until the version is known. A server is named by its host, always.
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
const out = join(mkdtempSync(join(tmpdir(), 'server-chip-test-')), 'serverLabel.mjs')
writeFileSync(out, transformSync(readFileSync(join(here, '../src/utils/serverLabel.ts'), 'utf8'), { loader: 'ts', format: 'esm' }).code)
const { serverLabel, serverChip } = await import(out)

const OTHER = { origin: 'https://varic.example', host: 'varic.example' }
const ACME = { origin: 'https://varic.acme.com', host: 'varic.acme.com' }

test('every server is its bare host: no kind of server has a name of its own', () => {
  assert.equal(serverLabel(OTHER), 'varic.example')
  assert.equal(serverLabel(ACME), 'varic.acme.com')
  assert.equal(serverLabel({ host: '127.0.0.1:5175' }), '127.0.0.1:5175')
  for (const file of ['../src/utils/serverLabel.ts', '../src/components/ServerChip.tsx']) {
    assert.doesNotMatch(readFileSync(join(here, file), 'utf8'), /isCloud\b|Varic Cloud/, file)
  }
})

test('the chip: name and the server\'s version, offline, or the name alone', () => {
  assert.deepEqual(serverChip(ACME, { version: '1.5.2' }), { text: 'varic.acme.com', version: 'v1.5.2', offline: false, label: 'Server https://varic.acme.com, version 1.5.2' })
  assert.deepEqual(serverChip(OTHER, { version: '1.6.0' }), { text: 'varic.example', version: 'v1.6.0', offline: false, label: 'Server https://varic.example, version 1.6.0' })
  assert.deepEqual(serverChip(ACME, { offline: true }), { text: 'varic.acme.com', version: 'offline', offline: true, label: 'Server https://varic.acme.com, offline' })
  for (const v of [null, { version: null }]) {
    assert.deepEqual(serverChip(ACME, v), { text: 'varic.acme.com', version: null, offline: false, label: 'Server https://varic.acme.com' })
  }
})

test('the chip is mounted in the title bar on desktop only, first in the right group', () => {
  const nav = readFileSync(join(here, '../src/design-system/components/Nav.tsx'), 'utf8')
  // The app's own screens AND the ones it shows from the server (its cloud view: Settings,
  // Skills), where the chip went missing.
  assert.match(nav, /\{\(isDesktop \|\| isCloudWindowHost\(\)\) && <ServerChip \/>\}/)
  assert.ok(nav.indexOf('<ServerChip />') < nav.indexOf('toggleDebug}'), 'left of the log toggle')
  const chip = readFileSync(join(here, '../src/components/ServerChip.tsx'), 'utf8')
  assert.match(chip, /<Tooltip label=\{server\.origin\}>/, 'the full origin on hover')
  assert.match(chip, /tabIndex=\{0\}/, 'and on keyboard focus')
  assert.doesNotMatch(chip, /@chakra-ui\/react/)
})

test('web Settings names the server\'s version, from the anonymous /api/version/', () => {
  const svc = readFileSync(join(here, '../src/services/versionService.ts'), 'utf8')
  assert.match(svc, /api\.get\('\/api\/version\/'/, 'the exact path, trailing slash: the server does not redirect')
  const pane = readFileSync(join(here, '../src/pages/DevToolsPage/TeamTab/AccountPane.tsx'), 'utf8')
  assert.match(pane, /versionService\.get\(\)/)
  assert.match(pane, /<InfoRow label="Server version" value=\{serverVersion \? `v\$\{serverVersion\}` : '—'\}/)
})

test('the web build\'s own version is the release: the repo root VERSION', () => {
  const vite = readFileSync(join(here, '../vite.config.js'), 'utf8')
  assert.match(vite, /readFileSync\(resolve\(_here, '\.\.\/\.\.\/VERSION'\)/)
})

test('in the cloud view the chip is the page\'s own server and its own /api/version/', () => {
  const chip = readFileSync(join(here, '../src/components/ServerChip.tsx'), 'utf8')
  assert.match(chip, /!window\.varic && isCloudWindowHost\(\)/)
  assert.match(chip, /origin: window\.location\.origin, host: window\.location\.host/)
  assert.match(chip, /versionService\.get\(\)/)
  assert.match(chip, /setHosted\(\{ offline: true \}\)/, 'unreachable reads offline, as on the bridge')
})

// A server deployed while the app is open: chip, About and the behind strip show its new version
// without a relaunch — the shell pushes it (desktop lib/updates.js), its own focus re-check
// throttled there. The page never re-reads on focus: with the server down every read is a fetch.
test('the server version is read on mount and taken from the shell\'s push, never on focus', () => {
  const hook = readFileSync(join(here, '../src/hooks/useServerVersion.ts'), 'utf8')
  assert.doesNotMatch(hook, /addEventListener/)
  assert.match(hook, /const off = window\.varic\?\.onServerVersion\?\.\(/)
  assert.match(hook, /if \(typeof off === 'function'\) off\(\)/)
  for (const file of ['../src/components/ServerChip.tsx', '../src/pages/DevToolsPage/WorkspaceSettings/AboutApp.tsx', '../src/components/AppBehindBanner.tsx']) {
    const src = readFileSync(join(here, file), 'utf8')
    assert.match(src, /useServerVersion\(\)/, file)
    assert.doesNotMatch(src, /varic\?\.serverVersion/, file)
  }
})
