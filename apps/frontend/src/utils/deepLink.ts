// Carrying a DevTools destination through the project pick.
//
// The Chrome extension's `Connect` button opens /open?tab=settings&section=siteorigins&origin=…
// (the hand-off interstitial, which fires varic:// at the desktop app; the desktop's
// lib/deeplink.js lands it on /devtools/projects carrying the same keys) and CANNOT send a
// project_id: the whole reason it is red is that this origin has no project yet, so there is
// no id to send. /devtools with no project_id asking for a project's page (`needsProject`)
// bounces to the projects list, and the ask used to die there — the human landed on a bare project page having been promised Site origins.
//
// The ask rides as the SAME two params on the projects-list URL, not as a `next=<url>` and
// not as remembered state. Three reasons, in order of weight:
//   * it cannot become an open redirect. `next=` is attacker-influenceable and needs
//     LoginPage's `safeNext` parser to stay safe; these two values can only ever produce
//     /devtools?project_id=<n> with two opaque params on it.
//   * it cannot go stale. The ask lives in the URL of the page that is waiting on it, so
//     leaving that page forgets it. Sidebar project switches build their own /devtools URL
//     and never come near this — nothing to expire, nothing to clear.
//   * it survives a reload and a trip through /login?next=, which router state does not.
//
// A leaf: no react, no router, no service layer — plain strings in, plain strings out
// (apps/frontend/test/deep_link.test.mjs).

// `tab` is the destination and `section` refines it; a `section` with no `tab` is not an
// ask for anything, so it never travels alone. `origin` rides with them since the
// extension's Connect started sending the page it was on — safe to carry because it is a
// PREFILL for the Site origins input and nothing more: the desktop parser validated it on
// the way in, and the pane never acts on it until the human presses Claim.
//
// `twin` is a HOSTED project id the extension keyed a build link by, for a project that runs
// on some computer's app. Ids here and there both count from 1, so it can never be read as a
// project_id, and nothing on this side can say which project it stands for: the projects
// list says so and drops it (`hasTwinAsk`). `run` is carried ONLY beside a `twin`; alone it
// names a run in nowhere. Nothing else is carried; a `conv` or `stream` from the old URL
// would still be a deep link into an unpicked project.
const CARRIED = ['tab', 'section', 'origin', 'twin', 'run'] as const

// The two keys that ride the LIST url only. A project a human picked by hand is, by
// definition, not the project the link named — so neither the twin nor its run may follow
// the pick.
const LIST_ONLY: ReadonlySet<string> = new Set(['twin', 'run'])

function carried(search: string, forPick = false): URLSearchParams {
  const asked = new URLSearchParams(search)
  const out = new URLSearchParams()
  if (!asked.get('tab')) return out
  for (const key of CARRIED) {
    if (forPick && LIST_ONLY.has(key)) continue
    if (key === 'run' && !asked.get('twin')) continue
    const value = asked.get(key)
    if (value) out.set(key, value)
  }
  return out
}

// The settings sections the WORKSPACE has. Any other `section` is a project's. `server` is the
// retired My model address: navigation.ts sends it on to `providers` (`modelsTabRedirect`).
// `naming` is the workspace's too: a project's Settings › Naming only shows what it inherits.
const WORKSPACE_SECTIONS: readonly string[] = ['providers', 'intelligence', 'computer', 'server', 'naming']
// Tabs only a project has.
const PROJECT_ONLY_TABS: readonly string[] = ['streams', 'workflows', 'setup', 'changes']

/** Does a /devtools address with NO project_id ask for something only a project has? Then the
 *  workspace shell cannot answer it, and it goes to the project list to be picked
 *  (`projectsRedirectUrl`). Everything else is the workspace's own page. */
export function needsProject(search: string): boolean {
  const asked = new URLSearchParams(search)
  if (asked.get('stream') || asked.get('twin') || asked.get('origin')) return true
  const tab = asked.get('tab') ?? ''
  if (PROJECT_ONLY_TABS.includes(tab)) return true
  const section = asked.get('section')
  return tab === 'settings' && !!section && !WORKSPACE_SECTIONS.includes(section)
}

/** Where /devtools sends someone who has not picked a project — remembering what they
 *  asked for, if they asked for anything. They still land on the list and still pick. */
export function projectsRedirectUrl(search: string): string {
  const pending = carried(search).toString()
  return pending ? `/devtools/projects?${pending}` : '/devtools/projects'
}

/** Opening a project FROM the projects list: the destination the list was carrying, if it
 *  was carrying one. On a list nobody was redirected to, this is the plain project URL. */
export function openProjectUrl(projectId: number, search: string): string {
  const params = new URLSearchParams({ project_id: String(projectId) })
  // forEach, not for-of: the app targets ES2020 without DOM.Iterable, so URLSearchParams
  // has no iterator here.
  carried(search, true).forEach((value, key) => params.set(key, value))
  return `/devtools?${params}`
}

const POSITIVE_INT = /^[1-9]\d*$/

/** Does this projects-list URL name a hosted project by `twin`? `tab` is required for the
 *  same reason `carried` requires it: without a destination there is no ask. */
export function hasTwinAsk(search: string): boolean {
  const params = new URLSearchParams(search)
  return POSITIVE_INT.test(params.get('twin') ?? '') && Boolean(params.get('tab'))
}

/** The list url with the twin ask REMOVED, so the human keeps the rest of the ask
 *  (tab/section/origin) and a later pick cannot pick up a run the link meant for another
 *  project. */
export function projectsListWithoutTwin(search: string): string {
  const rest = new URLSearchParams(search)
  rest.delete('twin')
  rest.delete('run')
  const pending = rest.toString()
  return pending ? `/devtools/projects?${pending}` : '/devtools/projects'
}
