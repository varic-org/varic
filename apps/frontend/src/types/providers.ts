// The provider-connection vocabulary: which provider, what state its credential is in,
// and why a saved one may not be usable.
//
// It is global because three trees speak it — `components/ProviderConnections/` and
// `components/credentialLive.ts` render it, `hooks/useProviderConnections.ts` holds it,
// and `pages/ProjectsPage/` (the create wizard and the subscription section) both reads
// and writes it. It used to live in the ProviderConnections LEAF, whose own comment
// explained that it had to sit in a module importing nothing so the family could not
// form a cycle. `src/types/` IS that module, by construction and for the whole app —
// so the constraint that put it in a leaf is what puts it here.
//
// The five members move together on purpose: ConnRow is typed by ConnStatus and
// NotLiveReason, so splitting the union off from the row it describes would leave
// src/types/ importing back into the component tree — a cycle, and the exact inversion
// this folder exists to prevent.
//
// Which provider a row is for is the registry's own id (`src/providers/`), so no table maps
// one provider vocabulary onto another.
import type { ProviderId } from '../providers/types'

export type ConnKind = ProviderId

/** staged → the user chose it; nothing has run. connecting/paste/saving → in progress.
 *  connected → captured via the browser. token → pasted, and NOT verified.
 *  `saving` exists only where a paste is PERSISTED on the spot (an existing project);
 *  the create wizard holds the value until Create and goes straight to `token`. */
export type ConnStatus =
  'staged' | 'connecting' | 'paste' | 'saving' | 'connected' | 'token' | 'failed'

/** subscription → desktop: sign in with a browser, or paste a token.
 *  key → cloud: paste an API key. There is no browser on our runner to sign into. */
export type ConnMode = 'subscription' | 'key'

/** Why a SAVED credential is not usable in the RUNNING session.
 *
 *  Deliberately NOT a `ConnStatus`: STATUS_TEXT is an exhaustive Record over that
 *  union, so a new member cascades into four tables plus Row's `settled` predicate,
 *  which gates the ⋯ menu holding Reconnect and Replace token… — we would be locking
 *  a door on the strength of our own diagnosis. A sibling field says the same thing
 *  and touches no table.
 *
 *  `unconfirmed` is reachable only at the dialog level (the confirmation read failed),
 *  never on a row — `rejected` is reachable on BOTH, so that clause describes
 *  `unconfirmed` alone and not the union.
 *
 *  `rejected` is the VENDOR's answer, not ours, and it is a fourth state rather than a
 *  relabel of either neighbour: `needs_restart` says "saving it again here changes
 *  nothing" (false — a good token is exactly the cure) and `refused` says "that's our
 *  bug, not your credential" (false — it IS the credential). Reusing either rebuilds
 *  the reconnect loop with better manners. */
export type NotLiveReason = 'needs_restart' | 'refused' | 'unconfirmed' | 'rejected'

export interface ConnRow {
  kind: ConnKind
  status: ConnStatus
  /** Sanitized reason from MAIN. Never contains the credential. */
  error?: string | null
  /** The credential is stored, but this session can't use it. Carried alongside
   *  `status` rather than inside it, so `status` stays honest and no affordance is
   *  withdrawn. MUST be cleared by every action that ends or restarts an attempt, or
   *  a stale caveat outlives the attempt it described. */
  warning?: NotLiveReason | null
  /** tokencapture/codexauth failure code, e.g. 'unsupported' | 'canceled'. */
  code?: string | null
  /** Set when the paste lane was opened from a SETTLED row ("Replace token…").
   *  Cancel restores this instead of discarding the credential already parked. */
  prev?: ConnStatus
  /** Pasted subscription token, Claude only. Held here until Create seals it. */
  token?: string
  tokenError?: string | null
}
