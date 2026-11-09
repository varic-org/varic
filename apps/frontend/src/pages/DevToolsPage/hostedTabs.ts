// The workspace pages that are the TEAM's alone. On the desktop app's own page they open the
// hosted server's page in the cloud view (apps/desktop/lib/cloudview.js); the mixed pages
// (Projects, Agents, Settings — AI providers included, the team's keys typed there through the
// shell) and the landing AI Chat are drawn here. React-free: it is RUN by test/hosted_tabs.test.mjs.
const HOSTED_TABS = ['skills', 'integrations', 'runner']

/** The hosted path a workspace tab opens at in the desktop app, or null when it is drawn here. */
export function hostedTabPath(tab: string, section?: string): string | null {
  if (!HOSTED_TABS.includes(tab)) return null
  return `/devtools?tab=${tab}${section ? `&section=${encodeURIComponent(section)}` : ''}`
}

/** Where account and team settings open in the desktop app: the hosted server's page. The
 *  members and invitations are the hosted workspace's; this computer's own record is not one
 *  anybody can join. */
export function hostedSettingsPath(search: string): string {
  return `/settings${search}`
}
