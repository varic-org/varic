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
  const invite = INVITE.exec(new URL(next, origin).pathname)
  if (invite) {
    // safeNext already decoded once; a crafted `%25` leaves a stray `%` that would throw here,
    // and this runs in LoginPage's render.
    try {
      params.set('invite_token', decodeURIComponent(invite[1]))
    } catch {
      return '/signup'
    }
  } else params.set('next', next)
  return `/signup?${params.toString()}`
}
