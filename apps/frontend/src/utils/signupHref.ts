// `next` is attacker-influenceable via the URL. A prefix regex is not enough — `/\evil`,
// `/%5cevil`, and tab-hidden `/%09//evil` all resolve to a foreign origin — so resolve
// against our own origin and compare the parsed result.
const FALLBACK = '/devtools'
export function safeNext(raw: string | null, origin: string): string {
  if (!raw) return FALLBACK
  let url: URL
  try {
    url = new URL(decodeURIComponent(raw), origin) // malformed %-escapes throw
  } catch {
    return FALLBACK
  }
  if (url.origin !== origin) return FALLBACK
  if (url.pathname === '/login') return FALLBACK // no dead-end round trip
  return url.pathname + url.search + url.hash
}

/** `path` as the value of a `next=`. `safeNext` decodes once more than the query string does, so
 *  a `%` in the path is escaped first: without it a name holding `&` or `%` is cut. */
export const nextParam = (path: string): string => encodeURIComponent(path.replace(/%/g, '%25'))

/** A workspace name from an address: trimmed, and no longer than the server keeps. */
export const workspaceNameFrom = (raw: string | null): string => [...(raw ?? '').trim()].slice(0, 120).join('')

/** The server's create step, with the name filled in. */
export function createWorkspacePath(name = '', next = ''): string {
  return '/onboarding?mode=add&step=create'
    + (name ? `&name=${encodeURIComponent(name)}` : '') + (next ? `&next=${nextParam(next)}` : '')
}

/** "Already have an account? Sign in", from sign-up: the same destination. An invitation is
 *  redeemed on its own page; a named workspace is made on the create step. */
export function loginHref({ next = '', invite = '', workspace = '' }: { next?: string; invite?: string; workspace?: string }): string {
  const on = next === FALLBACK ? '' : next
  const to = invite ? `/invite/${encodeURIComponent(invite)}` : workspace ? createWorkspacePath(workspace, on) : on
  return to ? `/login?next=${nextParam(to)}` : '/login'
}

const INVITE = /^\/invite\/([^/?#]+)$/

// The login page's "Create an account" link. A signed-out invite link bounces to
// /login?next=/invite/<token>; a bare /signup there dropped the token, and an invite-only
// server then refused the very person who was invited (R443). So the token becomes the
// signup's invite_token. `next` is NOT carried for an invite: signup redeems the invitation
// itself, and landing back on /invite/<token> then reads "This invitation is no longer
// valid" to someone who just joined (self-host e2e, 2026-10-02).
export function signupHref(rawNext: string | null, origin: string): string {
  if (!rawNext) return '/signup'
  const next = safeNext(rawNext, origin)
  if (next === FALLBACK) return '/signup'
  const params = new URLSearchParams()
  const url = new URL(next, origin)
  const invite = INVITE.exec(url.pathname)
  // Sign-up makes the workspace itself, so the create step would make a second one.
  const workspace = url.pathname === '/onboarding' ? workspaceNameFrom(url.searchParams.get('name')) : ''
  if (invite) {
    // safeNext already decoded once; a crafted `%25` leaves a stray `%` that would throw here,
    // and this runs in LoginPage's render.
    try {
      params.set('invite_token', decodeURIComponent(invite[1]))
    } catch {
      return '/signup'
    }
  } else if (workspace) {
    params.set('workspace', workspace)
    const after = safeNext(url.searchParams.get('next'), origin)
    if (after !== FALLBACK) params.set('next', after.replace(/%/g, '%25'))
  } else {
    // Sign-up makes a workspace, so plain onboarding would finish at once: a new account still
    // has to be asked whether it came to join a team.
    const on = next === '/onboarding' ? '/onboarding?mode=add' : next
    params.set('next', on.replace(/%/g, '%25'))
  }
  return `/signup?${params.toString()}`
}
