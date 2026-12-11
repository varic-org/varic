// On the desktop app's own page, the workspace pages that are the TEAM's alone (Skills,
// Integrations, Models, Boxes) are the hosted server's: they open in the cloud view. The
// mixed pages (Projects, Agents, Settings) and the landing AI Chat (it runs on this computer)
// stay the app's own. Offline, a hosted page cannot open, and the page says so instead.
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
const read = (rel) => readFileSync(join(here, rel), 'utf8')
const { transformSync } = createRequire(import.meta.url)('esbuild')
const file = join(mkdtempSync(join(tmpdir(), 'hosted-tabs-')), 'hostedTabs.mjs')
writeFileSync(file, transformSync(read('../src/pages/DevToolsPage/hostedTabs.ts'), { loader: 'ts', format: 'esm' }).code)
const H = await import(file)

test('the team-only workspace pages open on the Varic server, with their section', () => {
  assert.equal(H.hostedTabPath('skills'), '/devtools?tab=skills')
  assert.equal(H.hostedTabPath('integrations', 'github'), '/devtools?tab=integrations&section=github')
  assert.equal(H.hostedTabPath('runner'), '/devtools?tab=runner')
})

test('Slack’s This computer connection is the app’s own page; its Cloud one is the server’s', () => {
  assert.equal(H.hostedTabPath('integrations', 'slack'), '/devtools?tab=integrations&section=slack')
  assert.equal(H.hostedTabPath('integrations', 'slack-computer'), null)
})

test('projects, AI Chat, agents and settings stay the app\'s own', () => {
  // Models is gone: its address redirects to Settings › AI providers, drawn here.
  for (const tab of ['projects', 'chat', 'agents', 'settings', 'streams', 'workflows', 'setup', 'models']) assert.equal(H.hostedTabPath(tab), null, tab)
})

test('the workspace rail opens them in the shell only; the web and the cloud view draw them', () => {
  const panels = read('../src/pages/DevToolsPage/capabilityPanels.tsx')
  assert.match(panels, /const hosted = hasCloudAccount\(\) \? hostedTabPath\(tab, section\) : null/)
  assert.match(panels, /hosted \? <HostedTab key=\{hosted\} path=\{hosted\} \/>/)
})

test('offline: one sentence and a way to try again, never a blank page', () => {
  const src = read('../src/pages/DevToolsPage/HostedTab.tsx')
  assert.match(src, /Needs your Varic server/)
  assert.match(src, /Try again/)
  assert.match(src, /openCloud\(open, withLook\(path, currentLook\(document\.documentElement\)\)\)/)
})

test('account and team settings in the app are the hosted workspace\'s: members and invitations live there', () => {
  // `/settings`, not `?tab=team`: an older hosted build has no team tab; a newer one redirects.
  assert.equal(H.hostedTabPath('team'), '/settings')
  assert.equal(H.hostedTabPath('team', 'teams'), '/settings?section=teams')
})
