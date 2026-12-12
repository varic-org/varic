// CONNECT WITH SIGN-IN — the words and rules behind a row someone signs in to on the vendor's
// own page, rather than pasting a token.
//
// A REACT-FREE LEAF, like `byAddress.ts`. The server says where a sign-in stands
// (`GET …/connections/{id}/oauth/status/`); this file turns that, plus what only the page
// knows (the wait ran out), into ONE row sentence, its colour and its one remedy — so the
// sentence and the button cannot disagree.
//
// Run: npm test -w apps/frontend  (test/sign_in.test.mjs)
import type { Connection, SignInStatusOut } from '../../../services/connectionTypes'
import type { CatalogPreset } from '../../../services/integrationsCatalogTypes'

export type SignInStatus = SignInStatusOut

/** How long the page waits for the browser to come back — the server's own window. */
export const WAIT_MS = 15 * 60 * 1000
export const POLL_MS = 2000

/** What the row shows: the server's state, sharpened by the two things only the page knows. */
export type Shown =
  | 'loading' | 'waiting' | 'connected' | 'expired' | 'left' | 'moved' | 'not_signed_in'
  | 'cancelled' | 'timed_out' | 'refused' | 'failed'

export function shownOf(status: SignInStatus | null, timedOut = false): Shown {
  if (!status) return 'loading'
  if (status.state === 'connected') return 'connected'
  if (timedOut && (status.state === 'waiting' || status.state === 'needs_sign_in')) return 'timed_out'
  switch (status.state) {
    case 'waiting': return 'waiting'
    case 'expired': return status.reason === 'left' ? 'left' : 'expired'
    case 'error':
      return status.error_code === 'access_denied' ? 'cancelled'
        : status.error_code === 'refused_address' ? 'refused' : 'failed'
    default: return status.reason === 'moved' ? 'moved' : 'not_signed_in'
  }
}

/** A row someone signs in to — `public_config.auth === 'oauth'`, written by the start call. */
export function isSignInRow(row: Pick<Connection, 'public_config'>): boolean {
  return row.public_config?.auth === 'oauth'
}

/** Whether a catalog preset can be connected by signing in. */
export function offersSignIn(preset: { auth_modes?: string[] } | null | undefined): boolean {
  return Boolean(preset?.auth_modes?.includes('oauth'))
}

/** The vendor a row signs in to, as the sentences name it: the catalog preset's name
 *  (`Sentry`, never `Sentry 2`), else the address's host (`logs.acme.com`). */
export function vendorOf(row: Pick<Connection, 'name' | 'public_config'>,
  presets: Pick<CatalogPreset, 'id' | 'name'>[] | null | undefined): string {
  const preset = presets?.find(p => p.id === row.public_config?.preset)
  if (preset) return preset.name
  const url = row.public_config?.url
  try { return new URL(String(url)).host || row.name } catch { return row.name }
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** `3 Dec`, plus the year when it is not this one. '' for no date. */
export function shortDate(iso: string | null, now: number): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const day = `${d.getDate()} ${MONTHS[d.getMonth()]}`
  return d.getFullYear() === new Date(now).getFullYear() ? day : `${day} ${d.getFullYear()}`
}

/** `Connected by You · 3 Dec` / `Connected by Priya · 3 Dec`. */
export function connectedLine(status: SignInStatus, now: number): string {
  const who = status.connected_by_you ? 'You' : (status.connected_by_name || 'someone')
  const when = shortDate(status.connected_at, now)
  return `Connected by ${who}${when ? ` · ${when}` : ''}`
}

export type SignInAction = 'connect' | 'reconnect' | 'retry' | 'token' | 'cancel'

export interface SignInVerdict {
  sentence: string
  color: string
  /** The one inline button, or null. Never `solid`: rows only ever use outline. */
  action: { kind: SignInAction; label: string; ariaLabel: string } | null
  /** The mark earns its brand colour only when connected; muted while nobody is. */
  tone: 'brand' | 'default' | 'muted'
}

export function signInVerdict(shown: Shown, status: SignInStatus | null, vendor: string, name: string, now: number): SignInVerdict {
  const opens = '(opens your browser)'
  const connect = { kind: 'connect' as const, label: 'Connect', ariaLabel: `Connect ${name} ${opens}` }
  const reconnect = { kind: 'reconnect' as const, label: 'Reconnect', ariaLabel: `Reconnect ${name} ${opens}` }
  const retry = { kind: 'retry' as const, label: 'Try again', ariaLabel: `Try signing in to ${name} again ${opens}` }
  const who = status?.connected_by_name || 'The connector'
  switch (shown) {
    case 'loading':
      return { sentence: 'Checking the sign-in…', color: 'fg.muted', action: null, tone: 'muted' }
    case 'waiting':
      return {
        sentence: `Finish signing in to ${vendor} in your browser…`, color: 'fg.muted', tone: 'default',
        action: { kind: 'cancel', label: 'Cancel', ariaLabel: `Cancel ${name} sign-in` },
      }
    case 'connected':
      return { sentence: connectedLine(status!, now), color: 'success.solid', action: null, tone: 'brand' }
    case 'expired':
      return { sentence: `Reconnect needed: ${who}’s sign-in stopped working`, color: 'warning.solid', action: reconnect, tone: 'default' }
    case 'left':
      return { sentence: `Reconnect needed: ${who} is no longer on this project`, color: 'warning.solid', action: reconnect, tone: 'default' }
    case 'moved':
      return { sentence: 'The address changed. Connect again to sign in.', color: 'warning.solid', action: connect, tone: 'muted' }
    case 'cancelled':
      return { sentence: `Sign-in cancelled in ${vendor}.`, color: 'fg.muted', action: retry, tone: 'muted' }
    case 'timed_out':
      return { sentence: 'Didn’t finish. The browser never came back.', color: 'fg.muted', action: retry, tone: 'muted' }
    case 'refused':
      return {
        sentence: `${vendor} won’t sign in to this server’s address. Use a token instead.`, color: 'warning.solid', tone: 'muted',
        action: { kind: 'token', label: 'Use a token', ariaLabel: `Use a token for ${name}` },
      }
    case 'failed':
      return { sentence: `Couldn’t finish signing in to ${vendor}. Try again.`, color: 'danger.solid', action: retry, tone: 'muted' }
    default:
      return { sentence: 'Not signed in. Steps skip it until someone connects.', color: 'warning.solid', action: connect, tone: 'muted' }
  }
}

/** The line under a waiting row: whose account the steps will act as. */
export function waitingLane(vendor: string): string {
  return `Steps will use your ${vendor} account. This page updates on its own.`
}

/** What a finished wait says in a toast, or '' while still waiting (or never waited). A
 *  Cancel (back to not signed in) says nothing more: the row already says it. */
export function settledToast(prev: Shown, next: Shown, vendor: string): string {
  if (prev !== 'waiting' || next === 'waiting' || next === 'not_signed_in') return ''
  if (next === 'connected') return `${vendor} connected.`
  return signInVerdict(next, null, vendor, vendor, 0).sentence
}

/** The callback's landing: `?signin=connected|error&conn=<id>&code=<error_code>`, as a
 *  toast for the tab the browser came back to, or null when the query says nothing. */
export function signInReturn(search: string, vendorOfConn: (id: number) => string): string | null {
  const q = new URLSearchParams(search)
  const said = q.get('signin')
  if (said !== 'connected' && said !== 'error') return null
  const vendor = vendorOfConn(Number(q.get('conn'))) || 'The server'
  const code = q.get('code')
  const what = said === 'connected' ? `${vendor} connected.`
    : signInVerdict(code === 'access_denied' ? 'cancelled' : code === 'refused_address' ? 'refused' : 'failed',
      null, vendor, vendor, 0).sentence
  return `${what} You can close this tab.`
}

/** The page that lands outside every gate (`/sign-in/return`): its one sentence. */
export function returnPageSentence(search: string): string {
  const q = new URLSearchParams(search)
  if (q.get('signin') === 'connected') return 'Signed in. You can close this tab and go back to Varic.'
  const code = q.get('code')
  if (code === 'access_denied') return 'Sign-in cancelled. You can close this tab.'
  if (code === 'refused_address') return 'The server won’t sign in to this address. Use a token instead in Varic.'
  return 'Couldn’t finish signing in. Close this tab and try again in Varic.'
}
