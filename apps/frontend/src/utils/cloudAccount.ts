// Who is signed in, in the desktop app. Only a user signed in to the Varic server uses the
// app, and that account is the SHELL's (apps/desktop/lib/cloudgate.js): the backend inside the
// app has one fixed local user who is nobody, and whose address must never be printed as if
// it were the person at the keyboard. Import-free: what to print, and how Log out is done.
//
// Run: npm test -w apps/frontend  (test/cloud_account.test.mjs)

/** What `window.varic.cloudAccount()` answers: three strings, or null when the server could
 *  not be asked and no workspace was ever noted. Offline it is the last active workspace
 *  alone (no email). No token. */
export interface CloudAccount {
  email: string
  name: string
  workspace: string
  /** The hosted workspaces this account has joined (a shell that predates them sends none). */
  workspaces?: CloudWorkspace[]
}

export interface CloudWorkspace { id: number; name: string; slug: string; active?: boolean }

/** The address to print. In the desktop app (`shell`) it is the hosted account's or nothing;
 *  everywhere else it is the session's own. */
export function shownEmail(shell: boolean, account: CloudAccount | null, sessionEmail: string): string {
  return shell ? account?.email ?? '' : sessionEmail
}

/** The workspace to print: the hosted account's when the shell told us one. */
export function shownWorkspace(account: CloudAccount | null, sessionWorkspace: string): string {
  return account?.workspace || sessionWorkspace
}

/** How Log out is done on this host, or null when there is nothing to sign out of.
 *  `shell`: the desktop app — sign out of the Varic server through the shell, which puts its
 *  sign-in page back. `web`: the server's own logout route. A plain browser on the app's
 *  backend has neither: its one user was signed in by the app, and no form can do it again. */
export function logoutLane(host: { shell: boolean; fixedUser: boolean }): 'shell' | 'web' | null {
  if (host.shell) return 'shell'
  return host.fixedUser ? null : 'web'
}

// ── The header's workspace switcher: names only, the same on every origin ──────────────

export interface SwitcherRow {
  key: string
  id: number
  name: string
  slug: string
  current: boolean
}

interface Joined { id: number; name: string; slug: string }

/** The switcher's rows. A workspace is the hosted one, never "local" or "cloud". On the app's
 *  own page (`shell`) they are the signed-in account's (the shell read them); everywhere else
 *  the page's own server's. */
export function switcherRows(
  joined: Joined[], currentId: number | null,
  on: { shell: boolean; cloud: CloudWorkspace[] | undefined },
): SwitcherRow[] {
  if (on.shell) {
    return (on.cloud ?? []).map(w => ({ key: `ws-${w.id}`, id: w.id, name: w.name, slug: w.slug, current: w.active === true }))
  }
  return joined.map(w => ({ key: `ws-${w.id}`, id: w.id, name: w.name, slug: w.slug, current: w.id === currentId }))
}

/** Where the switcher's Create/Join a workspace go; null hides them. The app's own backend has
 *  one user and one workspace, so alone it offers neither. With the shell signed in the rows are
 *  the server account's, so they open the server's onboarding in the cloud view, and `next` is
 *  an app path the view hands back (plain /devtools is not), on finish or cancel. */
export function addWorkspaceTarget(
  step: 'create' | 'join', host: { shell: boolean; fixedUser: boolean },
): { cloud: boolean; path: string } | null {
  const path = `/onboarding?mode=add&step=${step}`
  if (!host.fixedUser) return { cloud: false, path }
  return host.shell ? { cloud: true, path: `${path}&next=/devtools/projects` } : null
}
