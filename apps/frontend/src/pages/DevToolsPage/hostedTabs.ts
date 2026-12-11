// The workspace pages that are the TEAM's alone. On the desktop app's own page they open the
// hosted server's page in the cloud view (apps/desktop/lib/cloudview.js); the mixed pages
// (Projects, Agents, Settings — AI providers included, the team's keys typed there through the
// shell) and the landing AI Chat are drawn here. React-free: it is RUN by test/hosted_tabs.test.mjs.
const HOSTED_TABS = ['skills', 'integrations', 'runner', 'team']

/** The hosted path a workspace tab opens at in the desktop app, or null when it is drawn here.
 *  Teams & account opens at `/settings`, not `?tab=team`: the hosted server may run an older
 *  build that has no `team` tab, and a newer one redirects `/settings` to it (App.tsx). The
 *  members and invitations are the hosted workspace's; this computer's own record is not one
 *  anybody can join. */
export function hostedTabPath(tab: string, section?: string): string | null {
  if (!HOSTED_TABS.includes(tab)) return null
  // Slack's This computer connection is this app's own (lib/cloudroutes.js hands it back).
  if (tab === 'integrations' && section === 'slack-computer') return null
  const query = section ? `section=${encodeURIComponent(section)}` : ''
  if (tab === 'team') return `/settings${query ? `?${query}` : ''}`
  return `/devtools?tab=${tab}${query ? `&${query}` : ''}`
}
