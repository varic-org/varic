

type Tab = 'setup' | 'tickets' | 'agents' | 'workflows' | 'skills' | 'integrations' | 'chat' | 'streams' | 'models' | 'runner' | 'team' | 'settings' | 'projects'

// TWO rails, chosen by whether a project is open (the workspace-scope restructure).
// The WORKSPACE rail holds what belongs to the whole workspace — the project list first, then
// chat, agents, skills, integrations, and in the footer boxes and settings. The PROJECT rail
// holds what only a project has — its workstreams, its own chat, its workflows and its
// settings — under a "‹ Workspace" way back (Rail.tsx), which is not a tab.
// Board ('tickets') lives INSIDE a stream (the Chat|Board segmented control).
// ORDER IS THE RAIL'S ORDER, in both groups.
// 'setup' is DELIBERATELY absent. "How to run this project" is reached from the top bar's
// Setup repo control, which can say at rest whether varic knows how to start the project —
// something a rail button can never do. 'setup' stays in the Tab union, TAB_LABELS and
// tabIcons so `?tab=setup` still resolves and shell.tsx still mounts HowToRunTab.
// Knowledge and Rulebook are NOT here: they are Settings sections now (with ReasoningBank,
// the three memories sit together). `?tab=knowledge|rulebook` redirects — navigation.ts.
// 'models' is gone from both rails: every AI account, My model included, lives in ONE place —
// Settings › AI providers (a project's own: its Settings › AI). It stays in the Tab union and
// TAB_LABELS so `?tab=models` resolves to a redirect (navigation.ts `modelsTabRedirect`).
// 'team' (Teams & account) sits on BOTH rails, above Settings, but it is the workspace's: from
// a project it opens the workspace's page (navigation.ts `selectCapability`), so a project
// address never names it.
const WORKSPACE_RAIL: Tab[] = ['projects', 'chat', 'agents', 'skills', 'integrations', 'runner', 'team', 'settings']
const PROJECT_RAIL: Tab[] = ['streams', 'chat', 'workflows', 'team', 'settings']

// Every tab either rail shows, in one list: what has a panel in the shell.
const CAPABILITIES: Tab[] = ['chat', 'streams', 'agents', 'workflows', 'skills', 'projects', 'integrations', 'runner', 'team', 'settings']

/** The tabs a project's own address may name. Everything else on a project address is a
 *  workspace thing, and navigation.ts sends it to the workspace (`workspaceTabRedirect`). */
const PROJECT_TABS: Tab[] = [...PROJECT_RAIL.filter(t => t !== 'team'), 'setup']
/** The workspace's tabs a project address may NOT name — navigation.ts redirects them to the
 *  workspace. Derived, so the two lists cannot disagree. */
const WORKSPACE_ONLY_TABS: Tab[] = WORKSPACE_RAIL.filter(t => !PROJECT_TABS.includes(t))

const railFor = (projectId: number | null): Tab[] => (projectId === null ? WORKSPACE_RAIL : PROJECT_RAIL)
const tabsFor = (projectId: number | null): Tab[] => (projectId === null ? WORKSPACE_RAIL : PROJECT_TABS)

// The rail's bottom group — rendered after the spacer + divider, in CAPABILITIES order.
// Named here rather than spelled as a filter predicate in shell.tsx, because the rail had
// TWO hand-written predicates that had to stay each other's exact complement: a capability
// added to neither vanished from the rail entirely, in silence.
const RAIL_FOOTER: Tab[] = ['runner', 'team', 'settings']


// Every tab a URL may name. NOT the same list as CAPABILITIES, and the difference is the
// whole point: `setup` has a panel and an address but no rail icon, because its entry point
// is the "Setup repo" button in the top bar.
//
// This list exists because removing `setup` from CAPABILITIES silently broke its deep link —
// `?tab=setup` was validated against the RAIL and fell back to the default page, so the
// button opened the project home instead of the thing it named. A tab is reachable when it
// has a panel, not when it has an icon.
const REACHABLE_TABS: Tab[] = [...CAPABILITIES, 'setup']

const TAB_LABELS: Record<Tab, string> = {
  // Two lines on a 64px rail button, and that is accepted: 'Run' collides with
  // Runner one group below, which is a different thing entirely.
  setup: 'How to run',
  tickets: 'Board',
  agents: 'Agents',
  workflows: 'Workflows',
  skills: 'Skills',
  integrations: 'Integrations',
  // "AI Chat", not "Chat" (Ashwani, 2026-09-24): a rail that just says Chat reads as
  // messaging your team. The address stays `?tab=chat` — this is the label only.
  chat: 'AI Chat',
  streams: 'Workstreams',
  models: 'Models',
  // The machines the workspace runs on, in the words a person uses: never "runner" in user
  // copy. The address stays `?tab=runner`.
  runner: 'Workers',
  team: 'Teams & account',
  settings: 'Settings',
  projects: 'Projects',
}

/** Another project's address, on the same tab when the URL names a reachable one. Nothing else
 *  carries over: a chat, run or stream id belongs to the project being left. */
function projectHref(projectId: number, tab: string | null): string {
  return `/devtools?project_id=${projectId}${tab && PROJECT_TABS.includes(tab as Tab) ? `&tab=${tab}` : ''}`
}

/** A workspace tab's address. The project list keeps its own route: the extension's and the
 *  desktop shell's "pick a project" asks ride on it (utils/deepLink.ts). */
function workspaceHref(tab: Tab, section?: string): string {
  if (tab === 'projects') return '/devtools/projects'
  return `/devtools?tab=${tab}${section ? `&section=${section}` : ''}`
}

/** Where an old `/settings` link lands: Teams & account, in the shell. The section and the
 *  rest of the query ride along; a project does not, the tab being the workspace's. */
function settingsRedirect(search: string): string {
  const q = new URLSearchParams(search)
  q.delete('project_id')
  q.delete('tab')
  return `/devtools?${new URLSearchParams([['tab', 'team'], ...q])}`
}

/** The workspace's landing (an address naming nothing): AI Chat while the workspace has no
 *  project, Projects once it has one (R556). Null while the count is still being read, so the
 *  page waits rather than flashing one tab and jumping to the other. */
function landingTab(projectCount: number | null): Tab | null {
  if (projectCount === null) return null
  return projectCount > 0 ? 'projects' : 'chat'
}

/** "‹ Workspace" from a project: the workspace's project list — except in the desktop app's
 *  cloud view, where the list is the app's own (local) page and the workspace this project
 *  belongs to is the CLOUD one. There it is the cloud workspace's home, so a cloud project
 *  never drops its user into the local workspace — and that home is itself the landing, which
 *  with a project in the workspace is the list, handed back to the app's own combined page. */
function leaveProjectHref(cloudWindow: boolean): string {
  return cloudWindow ? '/devtools' : '/devtools/projects'
}

export {
  CAPABILITIES, PROJECT_RAIL, PROJECT_TABS, RAIL_FOOTER, REACHABLE_TABS, TAB_LABELS, WORKSPACE_ONLY_TABS, WORKSPACE_RAIL,
  landingTab, leaveProjectHref, projectHref, railFor, settingsRedirect, tabsFor, workspaceHref,
}
export type { Tab }
