// Workspace settings › About, on the desktop app's own page (pages/DevToolsPage/WorkspaceSettings/
// AboutApp.tsx): this app's version, its server and that server's version, Change server…, and
// the servers used on this computer with Switch and Forget (hidden only, the data stays).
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
const out = join(mkdtempSync(join(tmpdir(), 'about-app-test-')), 'serverLabel.mjs')
writeFileSync(out, transformSync(readFileSync(join(here, '../src/utils/serverLabel.ts'), 'utf8'), { loader: 'ts', format: 'esm' }).code)
const { lastUsed, forgettable } = await import(out)

const about = readFileSync(join(here, '../src/pages/DevToolsPage/WorkspaceSettings/AboutApp.tsx'), 'utf8')
const settings = readFileSync(join(here, '../src/pages/DevToolsPage/WorkspaceSettings/index.tsx'), 'utf8')
const groupSrc = readFileSync(join(here, '../src/pages/DevToolsPage/WorkspaceSettings/ServerNetwork.tsx'), 'utf8')

test('last used: day and short month, nothing when never', () => {
  assert.equal(lastUsed('2026-10-12T12:00:00.000Z'), 'Last used 12 Oct')
  assert.equal(lastUsed('2026-09-03T12:00:00.000Z'), 'Last used 3 Sep')
  assert.equal(lastUsed(null), null)
  assert.equal(lastUsed('not a date'), null)
})

test('Forget: never the current server or the default, only on a shell that has it, never when managed', () => {
  const row = { origin: 'https://old.example', host: 'old.example', current: false, isDefault: false, at: null }
  const bridge = { forgetServer: async () => ({ ok: true }) }
  assert.equal(forgettable(row, bridge, false), true)
  assert.equal(forgettable({ ...row, current: true }, bridge, false), false)
  assert.equal(forgettable({ ...row, isDefault: true }, bridge, false), false)
  assert.equal(forgettable(row, {}, false), false)
  assert.equal(forgettable(row, undefined, false), false)
  assert.equal(forgettable(row, bridge, true), false)
})

test('About is a section of its own, last in the rail: on the app\'s own page, and for admins on the web', () => {
  assert.match(settings, /groups\.mine\s*\? \['general', 'providers', 'intelligence', 'computer', 'naming', 'about'\] : \['providers', 'intelligence', 'naming', \.\.\.\(admin \? \['about' as const\] : \[\]\)\]/)
  assert.match(settings, /about: 'About'/)
  assert.match(settings, /\{section === 'about' && sections\.includes\('about'\) && <AboutApp app=\{groups\.mine\} workspaceId=\{workspace\?\.id \?\? null\} \/>\}/)
})

test('About: the design system only, the shell asked for what it shows, no vendor names', () => {
  for (const m of about.matchAll(/from '([^']+)'/g)) {
    assert.ok(!m[1].startsWith('@') || m[1] === '@varic/ui' || m[1] === '@varic/ui/icons', m[1])
  }
  assert.doesNotMatch(about, /@chakra-ui\/react/)
  assert.match(about, /const version = useServerVersion\(\)/)
  for (const call of ['server', 'servers', 'switchServer', 'chooseServer', 'forgetServer']) {
    assert.match(about, new RegExp(`window\\.varic[?!]\\.${call}\\b`), call)
  }
  assert.match(about, /forgettable\(row, window\.varic, locked\)/)
  assert.match(about, /Its data stays on this computer\./)
  assert.match(about, /Your organisation manages this app's server\./)
  assert.match(about, /aria-label=\{`Switch to \$\{/)
  assert.match(about, /aria-label=\{`Forget \$\{/)
  assert.doesNotMatch(about, /claude|anthropic|openai|gpt|gemini|llama|mistral|qwen/i)
})

test('About: every state the shell can be in has its branch', () => {
  // Loading: skeletons, not a dash, for the server and its version.
  assert.match(about, /if \(!v\) return <Skeleton/)
  assert.match(about, /!server \? <Flex direction="column" gap="8px" aria-busy="true"><Skeleton/)
  // A failed or rejected switch, change or forget is said on its row, never thrown away.
  assert.match(about, /catch \{\s*setErrors\(e => \(\{ \.\.\.e, \[origin\]: FAILED \}\)\)/)
  // Locked: no actions, the organisation sentence.
  assert.match(about, /\{!locked && window\.varic\?\.chooseServer &&/)
  assert.match(about, /\{!locked && window\.varic\?\.switchServer &&/)
  // An older shell (no `server` on the bridge): This app alone.
  assert.match(about, /\{hasServer && <Group id="about-server"/)
  assert.match(about, /\{hasServer && others\.length > 0 && <Group id="about-servers"/)
  // After a Forget: the next Switch, else Change server…, else the Server heading — never body.
  assert.match(about, /\(switches\.current\[focusNext\] \?\? change\.current \?\? document\.getElementById\('about-server'\)\)\?\.focus\(\)/)
  assert.match(groupSrc, /<Text id=\{id\} tabIndex=\{-1\}/)
})
