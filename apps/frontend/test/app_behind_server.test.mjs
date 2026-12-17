// The desktop app on an older release than its server says so under the header (R727).
//
// Run: node --test test/app_behind_server.test.mjs

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'app-behind-'))
const src = readFileSync(join(here, '../src/utils/appBehindServer.ts'), 'utf8')
writeFileSync(join(outDir, 'm.mjs'), transformSync(src, { loader: 'ts', format: 'esm' }).code)
const { appBehindServer } = await import(join(outDir, 'm.mjs'))

test('an app on an older release than its server is told to update', () => {
  const b = appBehindServer('1.0.3', '1.0.4')
  assert.equal(b.text, 'This server is v1.0.4; this app is v1.0.3. Update the app to get what is new.')
  assert.ok(appBehindServer('1.0.9', '1.1.0'))
  assert.ok(appBehindServer('0.9.9', '1.0.0'))
})

test('the same, a newer app, or anything unreadable says nothing', () => {
  assert.equal(appBehindServer('1.0.4', '1.0.4'), null)
  assert.equal(appBehindServer('1.0.5', '1.0.4'), null)
  assert.equal(appBehindServer('1.0.4-rc.1', '1.0.4'), null)
  assert.equal(appBehindServer(null, '1.0.4'), null)
  assert.equal(appBehindServer('1.0.3', undefined), null)
})

test('the strip is drawn in the header every signed-in page has', () => {
  const nav = readFileSync(join(here, '../src/design-system/components/Nav.tsx'), 'utf8')
  assert.match(nav, /<AppBehindBanner \/>/)
})

test("the strip's Update installs the downloaded update, like the header's, and both say so until it returns", () => {
  const strip = readFileSync(join(here, '../src/components/AppBehindBanner.tsx'), 'utf8')
  const nav = readFileSync(join(here, '../src/design-system/components/Nav.tsx'), 'utf8')
  const upd = readFileSync(join(here, '../src/utils/updateApp.ts'), 'utf8')
  const press = readFileSync(join(here, '../src/hooks/useUpdateApp.ts'), 'utf8')
  assert.match(upd, /return window\.varic\.installShellUpdate\(\)/)
  assert.match(press, /setBusy\(true\)/)
  // ok: the app is quitting to install — it stays busy; it could not, or failed: pressable again.
  assert.match(press, /updateApp\(\)\.then\(\(r\) => \{ if \(!isOk\(r\)\) setBusy\(false\) \}, \(\) => setBusy\(false\)\)/)
  assert.match(strip, /const \{ busy, press \} = useUpdateApp\(\)/)
  assert.match(strip, /\{ label: 'Update', onClick: press, busy \}/)
  assert.match(nav, /const \{ busy: installing, press: pressUpdate \} = useUpdateApp\(\)/)
  assert.match(nav, /onClick=\{pressUpdate\}/)
  assert.match(nav, /disabled=\{installing\}/)
  assert.match(nav, /installing \? `Installing v\$\{update\.version\}…` : updateLabel\(update\)/)
})

test('busy: the strip\'s button says Installing… and takes no second press', () => {
  const header = readFileSync(join(here, '../src/components/HeaderStrip.tsx'), 'utf8')
  assert.match(header, /busy\?: boolean/)
  assert.match(header, /disabled=\{action\.busy\}/)
  assert.match(header, /action\.busy \? 'Installing…' : action\.label/)
})

// A server deployed while the app is open: the strip appears without a relaunch.
test('the strip follows the server version as the shell pushes it, not only at mount', () => {
  const strip = readFileSync(join(here, '../src/components/AppBehindBanner.tsx'), 'utf8')
  assert.match(strip, /const server = useServerVersion\(\)/)
  assert.doesNotMatch(strip, /serverVersion\(\)/)
})
