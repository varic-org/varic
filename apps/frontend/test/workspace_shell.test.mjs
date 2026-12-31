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
//   4. the landing (`/`, `*`) is the workspace's AI Chat, with or without projects — and an
//      address naming a tab, a project or a chat still wins.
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
import { load as loadHook, mount } from '../test-support/hook_runtime.mjs'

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

const personalTabRedirect = (qs, personal = true) => {
  const run = new Function('TEAM_ONLY_TABS',
    `${lift('function personalTabRedirect', 'function personalTabRedirect')}; return personalTabRedirect`)(tabs.TEAM_ONLY_TABS)
  const next = run(new URLSearchParams(qs), personal)
  return next === null ? null : Object.fromEntries(next)
}

test('a personal workspace opens its Settings from a team-only address, never an empty page', () => {
  assert.deepEqual(personalTabRedirect('tab=team&section=members'), { tab: 'settings', section: 'general' })
  assert.deepEqual(personalTabRedirect('tab=runner'), { tab: 'settings', section: 'computer' })
  assert.equal(personalTabRedirect('tab=agents'), null)
  assert.equal(personalTabRedirect('tab=team', false), null, 'a team workspace keeps its own pages')
  assert.match(NAV, /\?\? personalTabRedirect\(searchParams, isAppBackendHost\(\)\)/)
})

test('the old Privacy address opens the workspace\'s Settings, from a project too', () => {
  const privacyRedirect = new Function(`${lift('function privacyRedirect', 'function privacyRedirect')}; return privacyRedirect`)()
  const to = (qs) => { const n = privacyRedirect(new URLSearchParams(qs)); return n && Object.fromEntries(n) }
  for (const qs of ['tab=team&section=privacy', 'project_id=3&tab=team&section=privacy']) {
    assert.deepEqual(to(qs), { tab: 'settings', section: 'privacy' })
  }
  assert.equal(to('tab=team&section=workspace'), null)
  assert.equal(to('tab=settings&section=privacy'), null)
  assert.match(NAV, /\?\? personalTabRedirect\([^\n]*\n\s*\?\? privacyRedirect\(searchParams\)/, 'a Local workspace goes to General first')
})

test('General, Privacy and About are the workspace\'s Settings, not a project\'s', () => {
  for (const section of ['general', 'privacy', 'about']) assert.equal(needsProject(`?tab=settings&section=${section}`), false, section)
})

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
  assert.equal(tabs.workspaceHref('settings', 'model'), '/devtools?tab=settings&section=model')
  assert.equal(tabs.workspaceHref('projects'), '/devtools/projects')
})

test('‹ Workspace: the project list, on every host', () => {
  assert.match(NAV, /const leaveProject = \(\) => navigate\(workspaceHref\('projects'\)\)/)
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

test('a project’s own pages, and every workspace address, are left alone', () => {
  assert.equal(redirect('project_id=3&tab=settings&section=rulebook'), null)
  assert.equal(redirect('project_id=3&tab=settings'), null)
  assert.equal(redirect('project_id=3&tab=workflows'), null)
  assert.equal(redirect('project_id=3'), null)
  assert.equal(redirect('tab=agents'), null)
  assert.equal(redirect(''), null)
})

test('the navigation effect applies it, after every other redirect', () => {
  assert.match(NAV, /\?\? rulebookTabRedirect\(searchParams\)\s*\?\? workspaceTabRedirect\(searchParams\)/)
})

// ── 3. what still needs a project ────────────────────────────────────────────────

test('the workspace answers its own addresses', () => {
  for (const qs of ['', '?tab=chat', '?tab=agents', '?tab=settings', '?tab=settings&section=providers',
    '?tab=settings&section=model', '?tab=settings&section=computer', '?tab=integrations&section=github',
    // The retired My model addresses are the workspace's: they redirect to AI providers, not to the list.
    '?tab=settings&section=server', '?tab=models']) {
    assert.equal(needsProject(qs), false, qs)
  }
})

test('the Naming link lands on Workspace settings › Naming, the issue-key rule outlined', () => {
  const href = (file, name) => {
    const m = src(file).match(new RegExp(`export const ${name} = ([^\\n]+)`))
    assert.ok(m, `${file} no longer exports ${name}`)
    return m[1]
  }
  const naming = href('pages/DevToolsPage/SettingsTab/NamingInherited.tsx', 'WORKSPACE_NAMING_HREF')
  assert.equal(naming, "'/devtools?tab=settings&section=naming'")
  assert.match(src('pages/DevToolsPage/WorkspaceSettings/IssueKeyRule.tsx'), /ISSUE_KEYS_FOCUS = 'issue-keys'/)
  for (const qs of ['?tab=settings&section=naming', '?tab=settings&section=naming&focus=issue-keys']) {
    assert.equal(needsProject(qs), false, qs)
  }
})

test('an address only a project can answer is picked first, carrying the ask', () => {
  for (const qs of ['?tab=streams', '?tab=workflows&run=4', '?tab=setup', '?stream=3',
    '?tab=settings&section=siteorigins&origin=https%3A%2F%2Fa.b', '?tab=settings&section=rulebook',
    '?tab=workflows&run=42']) {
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
  assert.match(app, /<Route path="\/devtools\/projects" element={<DevToolsPage \/>} \/>/)
})

// The hook itself, run at an address.
const nav = async (pathname, query) => {
  const { useDevToolsNav } = await loadHook(join(here, '../src/pages/DevToolsPage/navigation.ts'), {
    'react-router-dom': { useNavigate: () => () => {}, useLocation: () => ({ pathname }),
      useSearchParams: () => [new URLSearchParams(query), () => {}] },
    '../../utils/runnerStatus': { isAppBackendHost: () => false },
  })
  return mount(useDevToolsNav).tree
}

test('an address naming nothing is AI Chat at once, whatever the workspace holds', async () => {
  const at = await nav('/devtools', '')
  assert.deepEqual([at.capabilityTab, at.inCapability, at.projectId], ['chat', true, null])
  assert.equal((await nav('/devtools', 'project_id=3')).capabilityTab, 'chat')
})

test('an explicit tab, project list or room still wins over the landing', async () => {
  assert.equal((await nav('/devtools', 'tab=agents')).capabilityTab, 'agents')
  assert.equal((await nav('/devtools/projects', '')).capabilityTab, 'projects')
  const room = await nav('/devtools', 'project_id=3&stream=7')
  assert.deepEqual([room.inRoom, room.selectedStream], [true, 7])
})
