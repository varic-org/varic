// Teams & account lives in the left rail, directly above Settings, on both rails, and opens
// INSIDE the app shell: the top bar has no settings icon, and an old /settings link lands on
// the tab rather than on a page of its own (which remounted the whole tree and flashed).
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
const src = (rel) => readFileSync(join(here, '../src', rel), 'utf8')
const { transformSync } = createRequire(import.meta.url)('esbuild')
const file = join(mkdtempSync(join(tmpdir(), 'teams-rail-')), 'tabs.mjs')
writeFileSync(file, transformSync(src('pages/DevToolsPage/tabs.ts'), { loader: 'ts', format: 'esm' }).code)
const tabs = await import(file)

test('"Teams & account" sits in the rail footer, directly above Settings, on both rails', () => {
  assert.equal(tabs.TAB_LABELS.team, 'Teams & account')
  assert.deepEqual(tabs.RAIL_FOOTER.slice(-2), ['team', 'settings'])
  for (const rail of [tabs.railFor(null), tabs.railFor(4)]) {
    assert.equal(rail.indexOf('team') + 1, rail.indexOf('settings'))
  }
  assert.match(src('pages/DevToolsPage/tabIcons.tsx'), /function TeamIcon\(\) \{\s*return <Users /)
})

test('it is the workspace\'s: from a project it opens the workspace page', () => {
  assert.ok(tabs.WORKSPACE_ONLY_TABS.includes('team'))
  assert.match(src('pages/DevToolsPage/navigation.ts'),
    /: projectId === null \|\| WORKSPACE_ONLY_TABS\.includes\(t\)\s*\? navigate\(workspaceHref\(t, section\)/)
})

test('an old /settings link lands on the tab, keeping its section and query, never a project', () => {
  assert.equal(tabs.settingsRedirect(''), '/devtools?tab=team')
  assert.equal(tabs.settingsRedirect('?section=account'), '/devtools?tab=team&section=account')
  assert.equal(tabs.settingsRedirect('?section=workspace&look=dark&project_id=3&tab=x'),
    '/devtools?tab=team&section=workspace&look=dark')
  const app = src('App.tsx')
  assert.match(app, /<Route path="\/settings" element=\{<SettingsRedirect \/>\} \/>/)
  assert.match(app, /<Navigate to=\{settingsRedirect\(useLocation\(\)\.search\)\} replace \/>/)
})

test('it opens inside the shell: no page frame, no way back, no top-bar icon', () => {
  assert.match(src('pages/DevToolsPage/capabilityPanels.tsx'), /\{tab === 'team' && team && <TeamTab \/>\}/)
  const page = src('pages/DevToolsPage/TeamTab/index.tsx')
  assert.doesNotMatch(page, /PageShellSimple|Back to workspace|useNavigate/)
  assert.doesNotMatch(src('design-system/components/Nav.tsx'), /Workspace and account settings|navigate\('\/settings'\)/)
})
