import { DEFAULT_APP_BASE } from '../lanes'
import { authStatus } from './auth'

/**
 * The login-tab exchange: open Varic, let the human sign in normally, trade that SESSION for
 * a bearer token the extension keeps.
 *
 * WHY A TAB AND NOT A FORM IN THE PANEL. The only way to get an extension token is to already
 * be signed in as the human it will act as — `POST /extension/token/` is session-authenticated
 * on purpose (api_extension_auth.py). A password field in the panel would be a second place
 * credentials are typed, on a surface the customer's page shares a window with, to obtain
 * something the human's own session can already mint.
 *
 * WHY POLLING AND NOT A REDIRECT CATCH. There is nothing for the login page to redirect TO:
 * the extension has no callback URL and MV3 has no way to hand a page a continuation. So the
 * worker simply asks, on a timer, whether a session exists yet — the mint endpoint answers
 * that question by succeeding. The poll is cheap, it stops the moment it works, and it needs
 * no cooperation from the login page at all, which means it cannot be broken by a change to
 * one.
 *
 * WHAT MAKES IT RESTARTABLE. A designer who abandons a sign-in, or whose session expires
 * mid-build, presses the same control again. `begin()` cancels whatever was in flight before
 * starting — an attempt that resumed a half-dead one would inherit its timeout and look
 * broken for reasons nobody could see.
 *
 * THE TAB STAYS OPEN. This worker used to close the login tab the moment a token arrived,
 * as a courtesy. It no longer does: the page that tab shows is the designer's way to open
 * or download the desktop app (docs/private/EXTENSION_HANDOFF_PLAN.md), so closing it took away
 * the screen that says what to do next. The worker's only job here is to notice.
 */
const CONNECT_PATH = '/extension/connect'

/**
 * WHERE THE LOGIN PAGE LIVES, which is not always where the API lives.
 *
 * In production nginx serves the app and proxies `/api/` from ONE origin, so the API base is
 * also the app base and this default is right. A local stack is split — Vite on one port,
 * Django on another — and pointing the login tab at the API origin opens a 404 that the
 * poll then waits on until it times out. That reads as "signing in is broken" with nothing
 * anywhere saying why, which is why this is a separate knob rather than an assumption.
 *
 * `VARIC_APP_BASE=http://localhost:5175 npm run build` for the split case.
 *
 * RESOLVED IN src/lanes.ts, beside the API base it falls back to, and re-exported here under
 * the name it has always had. The panel opens app URLs too now (`See the build ↗`) and may
 * not import from this directory — the credential lives here.
 */
export { DEFAULT_APP_BASE }

/** Long enough for a real sign-in including a password manager and a second factor. */
export const SIGN_IN_TIMEOUT_MS = 3 * 60 * 1000
const POLL_MS = 2000

export type SignInState =
  | { phase: 'idle' }
  | { phase: 'waiting' }
  | { phase: 'signed_in'; account: string }
  | { phase: 'failed'; reason: string }

let attempt = 0
let state: SignInState = { phase: 'idle' }

export function signInState(): SignInState {
  return state
}

/**
 * Ask the server to mint a token for whoever is signed in right now.
 *
 * `credentials: 'include'` is the whole mechanism — the worker fetches on the extension's
 * own origin, and the manifest's host permission for the API is what lets the browser attach
 * that origin's session cookie. Signed out, this is a 401/403 and the poll simply goes round
 * again; there is no separate "are they signed in yet" endpoint to keep in step with it.
 */
/**
 * Has a token arrived yet?
 *
 * THE WORKER DOES NOT MINT, and the reason is worth keeping: `POST /extension/token/` is
 * session-authenticated, and a request from `chrome-extension://<id>` fails Django's CSRF
 * ORIGIN check no matter what header it carries — that origin is not in
 * CSRF_TRUSTED_ORIGINS and cannot be, since an unpacked build gets a different id per
 * profile. The session cookie reaches the worker fine (a GET succeeds); it is only the
 * unsafe method that is refused. Proven by driving a real browser, not reasoned from docs.
 *
 * So `/extension/connect` mints on the app's own origin and posts the token to the page,
 * the content script forwards it, and this just watches storage for the result.
 */
async function tokenArrived(): Promise<{ account: string } | null> {
  const status = await authStatus()
  return status.signed_in ? { account: status.account ?? 'your account' } : null
}

/**
 * Start (or restart) signing in. Resolves when it settles, one way or the other.
 *
 * The caller is NOT told to retry: a failed sign-in leaves the marks untouched and the same
 * control on screen, which is the whole retry mechanism.
 */
export async function begin(appBase: string = DEFAULT_APP_BASE): Promise<SignInState> {
  const mine = ++attempt
  state = { phase: 'waiting' }

  try {
    // The connect page sits behind the session guard, so an unauthenticated visit bounces
    // to /login?next=… and lands back here once they are in. One URL covers both cases.
    await chrome.tabs.create({ url: `${appBase}${CONNECT_PATH}`, active: true })
  } catch {
    // A browser that refuses a new tab is not a reason to give up: the human may already
    // be signed in elsewhere, and the poll below answers that without any tab at all.
  }

  const deadline = Date.now() + SIGN_IN_TIMEOUT_MS
  while (Date.now() < deadline) {
    // A newer attempt has taken over — this one stops without touching shared state, or it
    // would overwrite the newer attempt's result with its own stale one.
    if (mine !== attempt) return state
    const got = await tokenArrived()
    if (got !== null) {
      if (mine !== attempt) return state
      state = { phase: 'signed_in', account: got.account }
      return state
    }
    await new Promise((r) => setTimeout(r, POLL_MS))
  }

  if (mine !== attempt) return state
  state = {
    phase: 'failed',
    reason: 'Signing in timed out. Your marks are still here — press Sign in to try again.',
  }
  return state
}

/** Abandon whatever is in flight. Used when the designer signs out. */
export function cancel(): void {
  attempt++
  state = { phase: 'idle' }
}
