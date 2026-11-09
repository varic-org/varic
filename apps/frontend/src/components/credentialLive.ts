// What to say when a credential is on disk but the RUNNING session does not hold it.
//
// The bug this exists for: MAIN captures a credential, hands it to the running backend,
// and used to swallow that hand-off's outcome entirely — so the UI painted "✓ Connected" over an empty session. The next scan
// 401'd, and the 401's copy told the user to press Reconnect, which came straight
// back through the failing code. THE REMEDY THE ERROR RECOMMENDED REPRODUCED THE
// ERROR. Breaking that loop is the whole job, and the clause that does it is
// "saving it again here changes nothing" — cancel that instruction, or nothing else
// here matters.
//
// PURE, ZERO JSX, deliberately: the React components in this family ship untested
// (no React runner in this app; vitest is scoped to apps/extension), so every
// decision that CAN be tested is made here — a pure copy/decision module beside the
// components that render it.
//
// `ConnKind`/`NotLiveReason` come from src/types/ (which imports nothing), never from
// ProviderConnections' index.tsx — that import would put a cycle through the component
// family. Callers that used to reach them through this module now import them from
// src/types/providers directly; laundering a shared union through whichever module
// happened to need it first is what made the vocabulary hard to find.
import type { ConnKind, NotLiveReason } from '../types/providers'
import { providerLabel } from '../providers/registry'

/** The bridge's answer for any of the three push sites (MAIN's ipc-credentials /
 *  ipc-connect). `live` is ABSENT on a shell built before liveness was reported, and
 *  `valid` on any shell built before the vendor was asked at all — two independent
 *  facts, and both read with `=== false`, never with `!`. */
export interface CredentialPushResult {
  ok: boolean
  error?: string
  live?: boolean
  /** The VENDOR's verdict on the credential the session took. Absent = we could not
   *  ask (the probe timed out, failed for a non-auth reason, or this shell has none). */
  valid?: boolean
  reason?: 'needs_restart' | 'refused' | 'rejected'
}

/**
 * Does this result carry a caveat, and which one? `null` ⇒ say nothing new.
 *
 * TESTS `live === false`, NEVER `!live`. An older Electron shell answers a bare
 * `{ ok:true }`, and a truthiness check would warn on every successful connect on
 * every shell built before this change — a new lie replacing the old one.
 *
 * A FAILED save carries no caveat either: nothing was stored, so "Saved, but…" would
 * be false. That path already has its own error line and stays `danger`.
 */
export function notLiveReason(res: CredentialPushResult): NotLiveReason | null {
  if (!res.ok) return null
  // THE VENDOR'S ANSWER OUTRANKS `live`, and it is a different question: the settled
  // shape is { live: true, valid: false } — the running session did take the token,
  // and the token is dead anyway. Gating this behind `live === false` would drop the
  // one verdict that cost a real round trip to learn. `valid === false`, never
  // `!valid`: absent is not false, exactly as for `live` below.
  if (res.valid === false || res.reason === 'rejected') return 'rejected'
  if (res.live !== false) return null
  // `refused` is the only reason we will assert without being told, because it
  // promises nothing. Guessing it from silence would tell someone their credential
  // was rejected and route them to a log when a relaunch might well fix it.
  return res.reason === 'refused' ? 'refused' : 'needs_restart'
}

/** A caveat plus how loudly to say it. `alert` (assertive) when it is the answer to
 *  the button the user just pressed — it contradicts a success they are expecting, so
 *  it must interrupt. `status` (polite) otherwise. */
export type Caveat = { reason: NotLiveReason; announce: 'alert' | 'status' } | null

/** The status line for every not-live reason. One string, because the caveat is what
 *  differs between them and the FACT — it is saved, this session can't use it — is not. */
export const NOT_LIVE_STATUS = 'Saved — not active in this session'

/** `Connected`, not `Set`: it matches the button's and SETTLED_NOW's vocabulary. */
export const LIVE_STATUS = 'Connected'

/** Not "Not set — needs subscription token": the line no longer lives inside the
 *  paste field, so it must stop being field-specific. */
export const NOT_CONNECTED_STATUS = 'Not connected'

const TITLE: Record<NotLiveReason, string> = {
  needs_restart: 'Saved, but this session can’t use it yet',
  refused: 'Saved, but this project’s session didn’t take it',
  unconfirmed: 'Connected, but we couldn’t confirm it',
  rejected: 'Saved, but it was rejected when we tried it',
}

const REMEDY: Record<NotLiveReason, string> = {
  // "Quit", not "close" — the window closes to the tray, so "Close varic" would be
  // advice that does nothing. And the second clause is the one that breaks the loop.
  needs_restart: 'Quit varic and open it again — credentials are loaded at startup, '
    + 'so saving it again here changes nothing.',
  // A relaunch is NOT reliably the cure here (some 404s clear on relaunch, a 422 from
  // a bug of ours never will), so this promises nothing. The first sentence exists
  // because the title reads as rejection, and someone who concludes their provider
  // account is broken goes and re-authorizes it — another loop.
  refused: 'That’s our bug, not your credential. Saving it again won’t help — send '
    + 'us the app log from Send feedback.',
  unconfirmed: 'Close this and reopen the model list.',
  // The ONE reason where re-saving IS the cure, so it must say so — the other two
  // spend their copy talking the user out of exactly that. It also may not promise a
  // relaunch (nothing about this machine is wrong) and may not blame us (it is the
  // credential). What is left is the only thing that works: get a new one.
  rejected: 'Sign in again and save the new credential here — this one is no longer '
    + 'valid, and nothing on this machine can revive it.',
}

/** What is unusable until the remedy is applied: the provider's, while the REMEDY above stays
 *  identical for every provider. */
const scope = (kind: ConnKind) => `Anything this project runs on ${providerLabel(kind)} stays signed out until then.`

/**
 * The two lines the warning box renders. Same words on both surfaces (the
 * credentials modal and the connect dialog) because they describe the same fact.
 *
 * `unconfirmed` renders the REMEDY alone: the credential DID land, only the
 * confirmation read failed, so naming what is signed out would be a guess.
 */
export function notLiveCopy(reason: NotLiveReason, kind: ConnKind): { title: string; body: string } {
  return {
    title: TITLE[reason],
    body: reason === 'unconfirmed' ? REMEDY[reason] : `${REMEDY[reason]} ${scope(kind)}`,
  }
}
