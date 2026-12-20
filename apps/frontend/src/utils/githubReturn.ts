// The way BACK from GitHub when the consent screen ran in a browser that is not the app.
//
// The hosted pages inside the desktop app send GitHub to the SYSTEM browser. Three pages there
// finish the trip — `/github/app` (hand GitHub's answer to the app), `/github/finish` (sign in, then take the same callback again) and
// `/github/return` (read why it was refused) — and this is the part of them that can be run
// without a browser: which keys may ride the resume, and what each refusal says.
//
// A leaf: no react, no router, no service layer (apps/frontend/test/github_return.test.mjs).

/** What GitHub puts on its redirect, and the whole of what is carried through the sign-in.
 *  An ALLOWLIST because `/github/finish` is a first-party URL anyone can link to: whatever
 *  else arrives on it must not reach the callback under our name. The backend's detour
 *  forwards the same four (`api_workflow_github_oauth_callback.py`). Change one, change both. */
const RESUME_KEYS = ['code', 'state', 'installation_id', 'setup_action'] as const

/** The query to resume the callback with, or null when there is nothing to resume.
 *  ONLY `state` IS REQUIRED: it is the one thing the callback trusts, and the org-request leg
 *  (`setup_action=request`) arrives with no `code` at all — GitHub minted nothing yet. */
export function resumeQuery(search: string): string | null {
  const got = new URLSearchParams(search)
  if (!got.get('state')) return null
  const out = new URLSearchParams()
  for (const key of RESUME_KEYS) {
    const value = got.get(key)
    if (value) out.set(key, value)
  }
  return out.toString()
}

// Reason codes minted by the GitHub App callback
// (agentbuilder/api_workflow_github_oauth_callback.py's `_back`).
// Its reason codes ARE its guard names, for the reason the Slack module records: seven
// failures collapsing into one bare `?github=error` makes "why can't I connect?"
// unanswerable without a database session.
export const GITHUB_REASONS: Record<string, string> = {
  github_denied: 'GitHub access was declined, so nothing was connected.',
  expired_state: 'The connection took too long and expired. Press “Connect GitHub” again — it’s valid for 15 minutes.',
  // The one failure a retry genuinely cannot fix on its own: the round trip was finished by
  // a different account than the one that started it, which is what per-user identity exists
  // to refuse (a token acts AS a person).
  not_the_initiator: 'That connection was finished by a different account. Sign in as the account you started from, then press “Connect GitHub” again.',
  exchange_failed: 'GitHub rejected the connection. If this repeats, check the App’s callback URL configuration.',
  missing_code: 'GitHub didn’t send anything back, so nothing was connected. Please try again.',
  missing_state: 'That link lost its signature, so nothing was connected. Press “Connect GitHub” again.',
  bad_state: 'That link’s signature didn’t check out, so nothing was connected. Press “Connect GitHub” again.',
}

// What differs when the sentence is read in the SYSTEM browser, beside the app rather than in
// it. `not_the_initiator`: "sign in as the account you started from" assumes one browser, and
// this is the second one — and it is also what a browser that never signed in is told, so the
// sentence must be true of both. `exchange_failed`: here the code waited through a sign-in, so
// the ordinary causes are that it ran out or was already used, not the App's configuration.
const DESKTOP_REASONS: Record<string, string> = {
  not_the_initiator: 'This browser isn’t signed in to Varic as the account the app is using. Sign out of Varic here if you are signed in as someone else, then press Connect GitHub in the app again.',
  exchange_failed: 'GitHub didn’t accept the connection — it took too long, or this link was already used. Check the app: if GitHub isn’t connected there, press Connect GitHub again.',
}

/** Whether `/github/return` offers to sign this browser out: the one reason it can fix. */
export const offersSignOut = (reason: string): boolean => reason === 'not_the_initiator'

/** The sentence `/github/return` prints for a reason code. The code comes off a URL anyone
 *  can write, so it only ever SELECTS a sentence — an unknown one is never echoed. */
export function githubReturnSentence(reason: string): string {
  return DESKTOP_REASONS[reason] || GITHUB_REASONS[reason]
    || 'GitHub didn’t finish connecting — please try again.'
}
