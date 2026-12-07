// A box on another release than its server says so: its version in the row's caption, a notice
// under the row (quiet for another patch, a highlighted panel for another minor or major) with
// Reinstall for an admin, on the Boxes page, in Settings › Box and in the ops console.
//
// Run: node --test test/box_version_notice.test.mjs

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const repo = join(here, '../../..')
const read = rel => readFileSync(join(repo, rel), 'utf8')
const { transformSync } = createRequire(import.meta.url)('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'box-version-'))
const src = read('apps/frontend/src/pages/DevToolsPage/Onboarding/onboardingState.ts')
writeFileSync(join(outDir, 'onboardingState.mjs'), transformSync(src, { loader: 'ts', format: 'esm' }).code)
const S = await import(join(outDir, 'onboardingState.mjs'))

const box = (over = {}) => ({
  name: 'box-a', online: true, enrolled: true, this_computer: false, last_seen_at: '2026-11-02T10:00:00Z',
  agent_version: '0.2.47', server_version: '0.2.47', version_state: 'match', ...over,
})

test('a box on the server release, one that has not said, and This computer get no notice', () => {
  assert.equal(S.versionNotice(box(), true), null)
  assert.equal(S.versionNotice(box({ version_state: 'unknown', agent_version: '' }), true), null)
  assert.equal(S.versionNotice(box({ this_computer: true, version_state: 'differs' }), true), null)
  assert.equal(S.versionNotice(box({ enrolled: false, version_state: 'differs' }), true), null)
})

test('another patch is a quiet line; behind says update, ahead says match the server', () => {
  assert.deepEqual(S.versionNotice(box({ agent_version: '0.2.46', version_state: 'differs' }), true), {
    strong: false, reinstall: true,
    text: 'This worker runs v0.2.46; the server is v0.2.47. Reinstall to update.',
  })
  assert.equal(S.versionNotice(box({ agent_version: '0.2.48', version_state: 'differs' }), true).text,
    'This worker runs v0.2.48; the server is v0.2.47. Reinstall to match the server.')
  assert.match(S.versionNotice(box({ agent_version: '0.2.47-rc.1', version_state: 'differs' }), true).text,
    /Reinstall to update\.$/, 'a pre-release is behind its release')
  assert.match(S.versionNotice(box({ agent_version: '0.2.47', server_version: '0.2.47-rc.2', version_state: 'differs' }), true).text,
    /Reinstall to match the server\.$/)
})

test('another minor or major is a highlighted panel that may not work', () => {
  for (const v of ['0.1.9', '0.3.0', '1.0.0']) {
    const n = S.versionNotice(box({ agent_version: v, version_state: 'incompatible' }), true)
    assert.equal(n.strong, true, v)
    assert.equal(n.text, `This worker runs v${v}; the server is v0.2.47. It may not work until you reinstall it.`)
  }
})

test('offline says last reported; a member is told to ask an admin and gets no button', () => {
  assert.match(S.versionNotice(box({ online: false, agent_version: '0.1.9', version_state: 'incompatible' }), true).text,
    /^This worker last reported v0\.1\.9; the server is v0\.2\.47\./)
  assert.deepEqual(S.versionNotice(box({ agent_version: '0.1.9', version_state: 'incompatible' }), false), {
    strong: true, reinstall: false,
    text: 'This worker runs v0.1.9; the server is v0.2.47. It may not work until a workspace admin reinstalls it.',
  })
  assert.match(S.versionNotice(box({ agent_version: '0.2.40', version_state: 'differs' }), false).text,
    /Ask a workspace admin to reinstall it\.$/)
})

test('the caption names the version, or says it is unknown, and nothing before a box connects', () => {
  assert.equal(S.versionLabel(box()), 'v0.2.47')
  assert.equal(S.versionLabel(box({ agent_version: '', version_state: 'unknown' })), 'version unknown')
  assert.equal(S.versionLabel(box({ agent_version: 'abc123f', version_state: 'unknown' })), 'version unknown')
  assert.equal(S.versionLabel(box({ last_seen_at: null })), '')
  assert.equal(S.versionLabel(box({ this_computer: true })), '')
})

test('Settings › Box: another minor makes Reinstall prominent even online, its lead the notice', () => {
  assert.deepEqual(S.reinstallOffer(box({ agent_version: '0.3.0', version_state: 'incompatible' }), true), {
    prominent: true, lead: 'This worker runs v0.3.0; the server is v0.2.47. It may not work until you reinstall it.',
  })
  assert.deepEqual(S.reinstallOffer(box({ agent_version: '0.2.46', version_state: 'differs' }), true), {
    prominent: false, lead: 'This worker runs v0.2.46; the server is v0.2.47. Reinstall to update.',
  })
  assert.deepEqual(S.reinstallOffer(box(), true), { prominent: false, lead: '' })
  assert.deepEqual(S.reinstallOffer(box({ online: false }), true), { prominent: true, lead: 'Worker offline? Reinstall it.' })
  assert.equal(S.reinstallOffer(box({ version_state: 'incompatible' }), false), null)
})

test('the Boxes page reinstalls the box its notice is under, with its own command', () => {
  const page = read('apps/frontend/src/pages/DevToolsPage/WorkspaceBoxes/index.tsx')
  assert.match(page, /notice=\{versionNotice\(b, admin\)\}/)
  assert.match(page, /useAddServer\(\{[^}]*reinstall: true/)
  assert.match(page, /reinstaller\.openFor\(b\.id\)/)
  assert.match(page, /<AddServerModal open=\{reinstaller\.modalOpen\}[^>]*reinstall=\{/)
  assert.match(page, /versionLabel\(b\)/)
  const notice = read('apps/frontend/src/pages/DevToolsPage/Onboarding/VersionNotice.tsx')
  assert.match(notice, /aria-label=\{`Reinstall \$\{name\}`\}/)
  assert.match(notice, /borderColor="warning\.solid" bg="warning\.subtle"/)
  assert.doesNotMatch(notice, /role="alert"/, 'a notice, not an error')
})

test('Settings › Box shows the version and the notice for the project box', () => {
  const section = read('apps/frontend/src/pages/DevToolsPage/SettingsTab/BoxSection.tsx')
  assert.match(section, /reinstallOffer\(current, admin\)/)
  assert.match(section, /versionNotice\(current, admin\)/)
  assert.match(section, /versionLabel\(current\)/)
})

test('the ops console reads the server verdict, never re-derives it', () => {
  const table = read('apps/control-panel/src/glance/BoxesTable.tsx')
  assert.match(table, /'VERSION'\]/)
  assert.doesNotMatch(table, /'AGENT'/)
  assert.match(table, /b\.version_state === 'incompatible'/)
  assert.match(table, /on another version than the server/)
  const shell = read('apps/control-panel/src/components/PageShell.tsx')
  assert.match(shell, /versions_differ/)
  assert.match(shell, /on another version/)
  assert.doesNotMatch(shell, /v !== server/)
})

test('a worker behind its server puts a banner on every page; an admin gets the way to it', () => {
  assert.equal(S.workersBehindBanner([box(), box({ this_computer: true, version_state: 'differs' })], true), null)
  assert.equal(S.workersBehindBanner([box({ enrolled: false, version_state: 'differs' })], true), null, 'never connected')
  const one = S.workersBehindBanner([box({ id: 1, agent_version: '0.2.46', version_state: 'differs' })], true)
  assert.equal(one.text, 'This server is now v0.2.47. Worker box-a runs v0.2.46. Reinstall to update.')
  assert.equal(one.action, 'Open Workers')
  assert.equal(one.strong, false)
  const two = S.workersBehindBanner([
    box({ id: 1, agent_version: '0.2.46', version_state: 'differs' }),
    box({ id: 2, name: 'box-b', agent_version: '0.1.9', version_state: 'incompatible' }),
  ], false)
  assert.equal(two.text, 'This server is now v0.2.47. 2 workers run another release. Ask a workspace admin to reinstall. Work on them may fail until then.')
  assert.equal(two.action, null)
  assert.equal(two.strong, true)
  assert.notEqual(one.key, two.key, '"Later" ends when the set behind changes')
})

test('the banner is mounted in the header every signed-in page draws', () => {
  const nav = read('apps/frontend/src/design-system/components/Nav.tsx')
  assert.match(nav, /<WorkersBehindBanner \/>/)
})
