// The workspace shell: /devtools with no project open is the WORKSPACE (Projects, AI Chat,
// Agents, Skills, Integrations · Workers, Teams & account, Settings), and a project has its
// own rail (Workstreams, AI Chat, Workflows · Teams & account, Settings). Four things hold it together, none of them
// visible in a screenshot:
//
//   1. the two rails, in order, and the labels the e2e drives by (`Boxes`, `Projects`);
//   2. an old project address naming a workspace tab REDIRECTS to the workspace
//      (`workspaceTabRedirect`), carrying its section and nothing of the project's;
//   3. a no-project address asking for a project's page still goes to the list to be picked
//      (`needsProject`), and everything else is the workspace's own page;
//   4. the landing (`/`, `*`) is the workspace: AI Chat while it has no project, Projects
//      once it has one (R556) — and only an address naming nothing is a landing.
//
// tabs.ts and deepLink.ts are react-free leaves, transpiled and RUN. The redirect is lifted
// out of navigation.ts (which imports the router) and RUN, like chat_landing.test.mjs does.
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
const out = mkdtempSync(join(tmpdir(), 'workspace-shell-'))
const src = (rel) => readFileSync(join(here, '../src', rel), 'utf8')
const load = async (rel, name) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(src(rel), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const tabs = await load('pages/DevToolsPage/tabs.ts', 'tabs.mjs')
const { needsProject, projectsRedirectUrl } = await load('utils/deepLink.ts', 'deepLink.mjs')

const NAV = src('pages/DevToolsPage/navigation.ts')
const lift = (from, to) => {
  const a = NAV.indexOf(from)
  assert.notEqual(a, -1, `navigation.ts no longer declares ${from}`)
  let i = NAV.indexOf('{', NAV.indexOf(to, a))
  let depth = 0
  for (; i < NAV.length; i++) {
    if (NAV[i] === '{') depth++
    else if (NAV[i] === '}' && --depth === 0) break
  }
  return transformSync(NAV.slice(a, i + 1), { loader: 'ts' }).code
}
const workspaceTabRedirect = new Function(
  'WORKSPACE_ONLY_TABS', `${lift('function workspaceTabRedirect', 'function workspaceTabRedirect')}; return workspaceTabRedirect`,
)(tabs.WORKSPACE_ONLY_TABS)
const redirect = (qs) => {
  const next = workspaceTabRedirect(new URLSearchParams(qs))
  return next === null ? null : Object.fromEntries(next)
}

// ── 1. the two rails ─────────────────────────────────────────────────────────────

test('the workspace rail, in order — Projects first', () => {
  assert.deepEqual(tabs.WORKSPACE_RAIL,
    ['projects', 'chat', 'agents', 'skills', 'integrations', 'runner', 'team', 'settings'])
  assert.deepEqual(tabs.railFor(null), tabs.WORKSPACE_RAIL)
})

test('the project rail, in order — and no workspace page a project address can name', () => {
  // Teams & account is ON it (above Settings) but it is the workspace's: selecting it leaves.
  assert.deepEqual(tabs.PROJECT_RAIL, ['streams', 'chat', 'workflows', 'team', 'settings'])
  assert.deepEqual(tabs.railFor(7), tabs.PROJECT_RAIL)
  for (const t of ['agents', 'skills', 'integrations', 'runner', 'projects', 'team']) {
    assert.ok(!tabs.tabsFor(7).includes(t), `${t} is a project tab`)
  }
  assert.ok(tabs.tabsFor(7).includes('setup'), '?tab=setup must still resolve in a project')
  // Models is no tab anywhere: My model lives in Settings › AI providers (navigation.ts redirects).
  assert.ok(!tabs.tabsFor(7).includes('models') && !tabs.tabsFor(null).includes('models'))
  assert.ok(!tabs.tabsFor(null).includes('streams'), 'the workspace has no workstreams')
})

test('the footer group on both rails is the RAIL_FOOTER tabs, in rail order', () => {
  assert.deepEqual(tabs.WORKSPACE_RAIL.filter(t => tabs.RAIL_FOOTER.includes(t)), ['runner', 'team', 'settings'])
  assert.deepEqual(tabs.PROJECT_RAIL.filter(t => tabs.RAIL_FOOTER.includes(t)), ['team', 'settings'])
})

test('"Your worker" is "Workers", and the project list has a label', () => {
  assert.equal(tabs.TAB_LABELS.runner, 'Workers')
  assert.equal(tabs.TAB_LABELS.projects, 'Projects')
  assert.match(src('pages/DevToolsPage/tabIcons.tsx'), /\bprojects:\s*\w+Icon\b/)
})

test('a workspace tab’s address; the project list keeps its own route', () => {
  assert.equal(tabs.workspaceHref('agents'), '/devtools?tab=agents')
  assert.equal(tabs.workspaceHref('settings', 'intelligence'), '/devtools?tab=settings&section=intelligence')
  assert.equal(tabs.workspaceHref('projects'), '/devtools/projects')
})

test('‹ Workspace: the project list here, the CLOUD workspace\'s home in the desktop app\'s cloud view', () => {
  assert.equal(tabs.leaveProjectHref(false), '/devtools/projects')
  assert.equal(tabs.leaveProjectHref(true), '/devtools')
  assert.match(NAV, /const leaveProject = \(\) => navigate\(leaveProjectHref\(isCloudWindowHost\(\)\)\)/)
})

test('switching project keeps a project tab and drops a workspace one', () => {
  assert.equal(tabs.projectHref(2, 'workflows'), '/devtools?project_id=2&tab=workflows')
  assert.equal(tabs.projectHref(2, 'agents'), '/devtools?project_id=2')
})

// ── 2. old project addresses go to the workspace ─────────────────────────────────

test('?project_id=N&tab=<workspace tab> redirects to the workspace tab', () => {
  for (const tab of ['projects', 'agents', 'skills', 'integrations', 'runner', 'team']) {
    assert.deepEqual(redirect(`project_id=3&tab=${tab}&conv=9&stream=4`), { tab }, tab)
  }
})

test('one list: every tab a project address names is left alone', () => {
  for (const tab of tabs.tabsFor(3)) assert.equal(redirect(`project_id=3&tab=${tab}`), null, tab)
  // `models` is not the workspace's either: modelsTabRedirect keeps the project (models_tab_route).
  assert.equal(redirect('project_id=3&tab=models'), null)
  assert.deepEqual(tabs.WORKSPACE_ONLY_TABS, tabs.WORKSPACE_RAIL.filter(t => !tabs.tabsFor(3).includes(t)))
  assert.match(NAV, /import \{ WORKSPACE_ONLY_TABS[^}]*\} from '\.\/tabs'/)
})

test('the section rides along; the project’s own params do not', () => {
  assert.deepEqual(redirect('project_id=3&tab=integrations&section=github&run=5'),
    { tab: 'integrations', section: 'github' })
})

test('the project Harness is the workspace’s now', () => {
  assert.deepEqual(redirect('project_id=3&tab=settings&section=intelligence'),
    { tab: 'settings', section: 'intelligence' })
})

test('a project’s own pages, and every workspace address, are left alone', () => {
  assert.equal(redirect('project_id=3&tab=settings&section=knowledge'), null)
  assert.equal(redirect('project_id=3&tab=settings'), null)
  assert.equal(redirect('project_id=3&tab=workflows'), null)
  assert.equal(redirect('project_id=3'), null)
  assert.equal(redirect('tab=agents'), null)
  assert.equal(redirect(''), null)
})

test('the navigation effect applies it, after every other redirect', () => {
  assert.match(NAV, /\?\? generalStreamRedirect\(searchParams\)\s*\?\? workspaceTabRedirect\(searchParams\)/)
})

// ── 3. what still needs a project ────────────────────────────────────────────────

test('the workspace answers its own addresses', () => {
  for (const qs of ['', '?tab=chat', '?tab=agents', '?tab=settings', '?tab=settings&section=providers',
    '?tab=settings&section=intelligence', '?tab=settings&section=computer', '?tab=integrations&section=github',
    // The retired My model addresses are the workspace's: they redirect to AI providers, not to the list.
    '?tab=settings&section=server', '?tab=models']) {
    assert.equal(needsProject(qs), false, qs)
  }
})

test('both Naming links land on Workspace settings › Naming, the issue-key rule outlined', () => {
  const href = (file, name) => {
    const m = src(file).match(new RegExp(`export const ${name} = ([^\\n]+)`))
    assert.ok(m, `${file} no longer exports ${name}`)
    return m[1]
  }
  const naming = href('pages/DevToolsPage/SettingsTab/NamingInherited.tsx', 'WORKSPACE_NAMING_HREF')
  assert.equal(naming, "'/devtools?tab=settings&section=naming'")
  assert.equal(href('pages/DevToolsPage/TicketsTab/deliveryFailure.ts', 'NAMING_HREF'), naming)
  assert.equal(href('pages/DevToolsPage/TicketsTab/deliveryFailure.ts', 'ISSUE_KEYS_HREF'), '`${NAMING_HREF}&focus=issue-keys`')
  assert.match(src('pages/DevToolsPage/WorkspaceSettings/IssueKeyRule.tsx'), /ISSUE_KEYS_FOCUS = 'issue-keys'/)
  for (const qs of ['?tab=settings&section=naming', '?tab=settings&section=naming&focus=issue-keys']) {
    assert.equal(needsProject(qs), false, qs)
  }
})

test('an address only a project can answer is picked first, carrying the ask', () => {
  for (const qs of ['?tab=streams', '?tab=workflows&run=4', '?tab=setup', '?stream=3',
    '?tab=settings&section=siteorigins&origin=https%3A%2F%2Fa.b', '?tab=settings&section=knowledge',
    '?tab=workflows&twin=33&run=42']) {
    assert.equal(needsProject(qs), true, qs)
  }
  assert.equal(projectsRedirectUrl('?tab=settings&section=siteorigins'), '/devtools/projects?tab=settings&section=siteorigins')
})

test('the page bounces only on /devtools, never on the list itself', () => {
  const page = src('pages/DevToolsPage/index.tsx')
  assert.match(page, /const pickFirst = projectId === null && needsProject\(searchParams\.toString\(\)\)/)
  assert.match(page, /if \(pickFirst\) navigate\(projectsRedirectUrl\(window\.location\.search\)\)/)
  // The list route shows the Projects tab whatever its query says, so a carried ask there
  // can never send it round again.
  assert.match(NAV, /const capabilityTab: Tab = onProjectList \? 'projects'/)
})

// ── 4. the landing ───────────────────────────────────────────────────────────────

test('/ and every unknown address land on the workspace', () => {
  const app = src('App.tsx')
  assert.match(app, /<Route path="\/" element={<Navigate to="\/devtools" replace \/>} \/>/)
  assert.match(app, /<Route path="\*" element={<Navigate to="\/devtools" replace \/>} \/>/)
  assert.match(app, /<Route path="\/devtools\/projects" element={<ProjectListRoute \/>} \/>/)
})

test('no project lands on AI Chat; one project or more lands on Projects', () => {
  assert.equal(tabs.landingTab(0), 'chat')
  assert.equal(tabs.landingTab(1), 'projects')
  assert.equal(tabs.landingTab(12), 'projects')
  assert.equal(tabs.workspaceHref(tabs.landingTab(0)), '/devtools?tab=chat')
  assert.equal(tabs.workspaceHref(tabs.landingTab(3)), '/devtools/projects')
})

test('until the projects are counted the landing is undecided — no tab flashes', () => {
  assert.equal(tabs.landingTab(null), null)
  const shell = src('pages/DevToolsPage/shell.tsx')
  assert.match(shell, /active=\{inCapability && !atLanding \? capabilityTab : null\}/)
  assert.match(shell, /\{atLanding \? \(/)
})

test('an explicit address wins: only an empty workspace address is a landing', () => {
  assert.match(NAV, /const atLanding = projectId === null && !onProjectList && searchParams\.toString\(\) === ''/)
})

test('the landing counts the local projects AND the cloud workspace\'s, then rewrites the address', () => {
  const hook = src('pages/DevToolsPage/useWorkspaceLanding.ts')
  assert.match(hook, /if \(!atLanding\) return/)
  assert.match(hook, /devtoolsService\.listProjects\(\)/)
  assert.match(hook, /window\.varic\?\.cloudProjects/)
  assert.match(hook, /landingTab\(local \+ remote\)/)
  assert.match(hook, /navigate\(workspaceHref\(tab\), \{ replace: true \}\)/)
  assert.match(src('pages/DevToolsPage/index.tsx'), /useWorkspaceLanding\(atLanding, navigate\)/)
})
