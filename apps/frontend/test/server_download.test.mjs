// A server's own download page (/download, pages/ServerDownloadPage.tsx; R683): this server's
// address and version, "Open in Varic app" (varic://connect), and the app of its major.minor for
// each platform from Varic's release feed (utils/serverDownload.ts).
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
const require = createRequire(import.meta.url)
const { transformSync } = require('esbuild')
const out = join(mkdtempSync(join(tmpdir(), 'server-download-test-')), 'serverDownload.mjs')
writeFileSync(out, transformSync(readFileSync(join(here, '../src/utils/serverDownload.ts'), 'utf8'), { loader: 'ts', format: 'esm' }).code)
const { PLATFORMS, appLine, downloads, releasesBase, versionsUrl } = await import(out)

const src = (p) => readFileSync(join(here, '../src', p), 'utf8')
const BASE = 'https://releases.example.com/desktop'
const file = (v, name, size = 430e6) => ({ file: name, path: `v/${v}/${name}`, sha256: 'ab', size })
const INDEX = {
  releases: [
    { version: '0.3.0', files: { 'macos-arm64': file('0.3.0', 'varic-0.3.0-arm64.dmg') } },
    { version: '0.2.48', files: { 'macos-arm64': file('0.2.48', 'varic-0.2.48-arm64.dmg') } },
    {
      version: '0.2.47',
      files: {
        'macos-arm64': file('0.2.47', 'varic-0.2.47-arm64.dmg'),
        'windows-x64': file('0.2.47', 'varic-0.2.47-x64-setup.exe', 210e6),
      },
    },
    { version: '0.1.9', files: { 'linux-x64': file('0.1.9', 'varic-0.1.9-x86_64.AppImage') } },
  ],
}
const byKey = (list) => Object.fromEntries(list.map((d) => [d.key, d]))

test('the platforms are the desktop release table, every one of them', () => {
  const { PLATFORMS: desktop } = require('../../desktop/lib/releases.js')
  assert.deepEqual(PLATFORMS.map((p) => p.key).sort(), Object.keys(desktop).sort())
})

test('the line is major.minor, pre-releases included; anything else is none', () => {
  assert.equal(appLine('0.2.47'), '0.2')
  assert.equal(appLine('1.10.0-rc.1'), '1.10')
  assert.equal(appLine('0.2'), '0.2')
  for (const v of [null, undefined, '', 'v0.2.47', 'latest', '0.x']) assert.equal(appLine(v), null, String(v))
})

test('each platform gets the newest release of the server\'s line that has a build for it', () => {
  const got = byKey(downloads(INDEX, '0.2.47', BASE))
  assert.deepEqual(got['macos-arm64'], {
    key: 'macos-arm64', label: 'macOS (Apple Silicon)', url: `${BASE}/v/0.2.48/varic-0.2.48-arm64.dmg`, version: '0.2.48', sizeMb: 430,
  })
  assert.equal(got['windows-x64'].url, `${BASE}/v/0.2.47/varic-0.2.47-x64-setup.exe`)
  assert.equal(got['windows-x64'].sizeMb, 210)
})

test('never another line: a newer minor, or an older one, is not offered', () => {
  const got = byKey(downloads(INDEX, '0.2.47', BASE))
  assert.ok(!Object.values(got).some((d) => d.version === '0.3.0' || d.version === '0.1.9'))
  assert.equal(byKey(downloads(INDEX, '0.3.1', BASE))['macos-arm64'].version, '0.3.0')
})

test('no build of the line for a platform: the feed\'s Other versions page at this version', () => {
  const linux = byKey(downloads(INDEX, '0.2.47', BASE))['linux-x64']
  assert.deepEqual(linux, {
    key: 'linux-x64', label: 'Linux (x64 AppImage)', url: `${BASE}/versions.html?v=0.2.47&platform=linux-x64`, version: null, sizeMb: null,
  })
})

test('an unreadable list (null, wrong shape, hostile paths) links every platform to Other versions', () => {
  for (const index of [null, {}, { releases: 'x' }, [], { releases: [null, 5, { version: 1 }] }]) {
    assert.ok(downloads(index, '0.2.47', BASE).every((d) => d.version === null && d.url.startsWith(`${BASE}/versions.html?`)), JSON.stringify(index))
  }
  const hostile = { releases: [{ version: '0.2.47', files: {
    'macos-arm64': { path: 'https://evil.example/x.dmg' },
    'windows-x64': { path: 'v/0.2.47/../../x.exe' },
    'linux-x64': { path: 'javascript:alert(1)' },
  } }] }
  assert.ok(downloads(hostile, '0.2.47', BASE).every((d) => d.version === null))
})

test('the feed: https only, a plain URL, trailing slash dropped; none when unset', () => {
  assert.equal(releasesBase({ desktopReleases: `${BASE}/` }), BASE)
  for (const v of [undefined, '', 'http://releases.example.com/desktop', 'javascript:alert(1)', 'https://x.example.com/a b', 5]) {
    assert.equal(releasesBase({ desktopReleases: v }), null, String(v))
  }
  assert.equal(releasesBase(undefined), null)
  assert.equal(versionsUrl(BASE, '0.2.47'), `${BASE}/versions.html?v=0.2.47`)
})

test('the route is outside every gate: no account, no app needed', () => {
  const app = src('App.tsx')
  const route = app.indexOf('path="/download"')
  assert.ok(route > 0)
  assert.ok(route > app.lastIndexOf('</Route>', app.indexOf('path="/open"')), 'after the gated block closes')
})

test('the page: this origin, the connect link, and no Open button over plain HTTP', () => {
  const page = src('pages/ServerDownloadPage.tsx')
  assert.match(page, /connectUrl\(origin\)/)
  assert.match(page, /window\.location\.protocol === 'https:'/)
  assert.match(page, /\{secure \? \(/, 'Open in Varic app only on https')
  assert.match(page, /The desktop app needs an https server/)
  assert.match(page, /Change server/)
  assert.doesNotMatch(page, /#[0-9a-fA-F]{3,6}\b/, 'tokens, no raw colours')
})

test('reached from the sign-in footer and Settings › Account, in a browser only', () => {
  assert.match(src('utils/plainBrowser.ts'), /export function isPlainBrowserHost\(\): boolean \{\n  return !isAppBackendHost\(\) && !isCloudWindowHost\(\)\n\}/)
  for (const f of ['pages/LoginPage.tsx', 'pages/DevToolsPage/TeamTab/AccountPane.tsx']) {
    const s = src(f)
    assert.match(s, /href="\/download"/, f)
    assert.match(s, /isPlainBrowserHost\(\)/, f)
  }
})
