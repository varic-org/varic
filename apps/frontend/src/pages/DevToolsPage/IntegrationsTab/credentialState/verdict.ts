// THE VERDICT — what a row SAYS about itself, and how it is painted.
//
// Split from the record logic next door because these are the answers a screenshot cannot
// check and a wrong one is invisible: "not checked yet" painted as danger accuses a token
// nobody has asked about; a brand-coloured mark on a rejected row is the screen being
// cheerful about a failure. `credentialState/index.ts` re-exports every name here, so
// `from './credentialState'` is still the one address.
//
// A REACT-FREE LEAF, with one type-only import, so a `node --test` file executes the real
// code rather than asserting about its source.
//
// Run: npm test -w apps/frontend  (test/credential_state.test.mjs)
import type { RecordState } from '../../../../services/connectionTypes'

/**
 * `unchecked` is the state the old two-state dot could not say. Set-but-never-asked is
 * NOT a failure — nothing rejected it, we simply have not asked the vendor — so it is
 * warning and never danger. Conflating the two is what made a good token look broken.
 *
 * FOUR OF THE SEVEN ARE THE WIRE'S (`RecordState`), classified by `credentials_core.state`
 * and served on the row. The three added here are the only ones a RECORD cannot be: `unset`
 * is the absence of a record, `checking` is a render flag over an in-flight request, and
 * `pending` is a grant nobody has approved yet — it lives on the user's account-level
 * `GitHubAccount`, not on any project's row, which is exactly why no row can carry it.
 */
export type ValidationState = RecordState | 'unset' | 'checking' | 'pending'
/**
 * The colour of the one sentence a row gets, as a semantic token.
 *
 * NEVER THE ONLY SIGNAL — the words are always rendered, which is why the dot that used to
 * sit beside them is gone: it said the same thing twice, once in a way a third of readers
 * cannot see.
 *
 * `unchecked` is WARNING and never danger, and that distinction is the whole reason the
 * three-state vocabulary exists: painting a token nobody has asked about in the colour of
 * one the vendor refused is an accusation the product has no evidence for.
 */
export const SENTENCE_COLOR: Record<ValidationState, string> = {
  unset: 'fg.muted',
  unchecked: 'warning.solid',
  // NOT amber. `unchecked` is amber because it is a to-do — somebody can clear it. `stored`
  // is a credential nothing here can ask about, so an amber warning on it is a task the user
  // is never able to finish, on every row of most of the catalog, forever.
  stored: 'fg.muted',
  checking: 'fg.muted',
  // THE SAME AMBER, and not a sixth colour. A grant waiting on an org admin is the same kind
  // of fact as `unchecked` — a to-do, with nothing refused — and a new colour on this screen
  // would have to mean something these five do not already say.
  pending: 'warning.solid',
  valid: 'success.solid',
  invalid: 'danger.solid',
  // WARNING, not danger, and the difference is a judgement about blame. A rejection is a
  // credential that does not work and may never have; an expired grant is one that worked
  // until its access ran out, which is ordinary and nobody's mistake. Amber says "there is
  // something for you to do"; red says "something is wrong with what you gave us".
  expired: 'warning.solid',
}
/** How a vendor's mark is painted. `brand` is the vendor's own colour; `default` is ink;
 *  `muted` is the quiet grey everything else on a settled row wears. */
export type MarkTone = 'muted' | 'default' | 'brand'
/**
 * COLOUR UNLESS IT FAILED, AND THIS IS THE ONLY PLACE THAT SAYS SO.
 *
 * A mark wears its brand colour unless the vendor REFUSED the credential (`invalid`) or it
 * ran out (`expired`). Slack purple on a row Slack has just rejected is the screen being
 * cheerful about a failure, so those two are grey. Not connected, not yet checked, checking
 * or waiting on an admin is no failure: the logo is the vendor's own, as in Browse
 * (decided 2026-12-15; until then only `valid` earned colour, and a logo looked different
 * on every screen). Whether a connection works is said by the row's sentence.
 *
 * It lives beside `SENTENCE_COLOR` so the two cannot drift: one map decides the sentence's
 * colour and one function decides the mark's, from the same five states, in the same file,
 * under the same test.
 */
export function markTone(state: ValidationState): MarkTone {
  return state === 'invalid' || state === 'expired' ? 'muted' : 'brand'
}
export function timeAgo(iso: string | null | undefined, now: number = Date.now()): string {
  if (!iso) return ''
  const at = new Date(iso).getTime()
  if (Number.isNaN(at)) return ''
  const secs = Math.max(0, (now - at) / 1000)
  if (secs < 60) return 'just now'
  if (secs < 3600) return `${Math.floor(secs / 60)}m ago`
  if (secs < 86400) return `${Math.floor(secs / 3600)}h ago`
  return `${Math.floor(secs / 86400)}d ago`
}
/**
 * The sentence of a check that NEVER REACHED the vendor, without its exception class — or ''.
 *
 * `credentials_core.validate._unreachable` writes exactly "Could not reach GitHub (<Class>)."
 * for a transport failure and stamps it like a refusal, so the row arrives `invalid`. Nothing
 * was said about the token: it is not-asked, and painting it as a rejection is the accusation
 * this vocabulary exists to stop. The row says so itself (`Connection.unreached`) on a backend
 * that serves the field; the sentence is read for the words, and for a backend that does not.
 */
export function unreachedNote(error = ''): string {
  const m = /^(Could not reach [^()]+?)(?: \(\w+\))?\.$/.exec(error.trim())
  return m ? `${m[1]}.` : ''
}
/** The state a served state is DRAWN as: a check that could not ask is `unchecked`. */
export function drawnState<S extends string>(state: S, error = '', unreached = false): S | 'unchecked' {
  return state === 'invalid' && (unreached || unreachedNote(error)) ? 'unchecked' : state
}
export interface LabelInput {
  error?: string
  validatedAt?: string | null
  now?: number
  /** The organisation whose admin has to approve us — `pending` only. OPTIONAL BECAUSE IT
   *  IS OFTEN UNKNOWN: GitHub's `setup_action=request` redirect names no account, so the
   *  callback has nothing to store. The sentence degrades rather than printing `undefined`
   *  or guessing an owner out of a repo list we do not have. */
  org?: string
}
/** The sentence beside the dot. Colour is never the only signal — this always renders. */
export function statusLabel(state: ValidationState, input: LabelInput = {}): string {
  const { error = '', validatedAt = null, now = Date.now(), org = '' } = input
  const ago = timeAgo(validatedAt, now)
  switch (state) {
    case 'unset':
      return 'Not connected'
    case 'unchecked': {
      const why = unreachedNote(error)
      return why ? `Could not check — ${why} The token is saved.` : 'Not checked yet'
    }
    case 'pending':
      // NAMES THE CONSEQUENCE, not just the wait. A row that said only "waiting for
      // approval" left the user to work out whether their runs would push in the meantime;
      // they will not, and the whole point of storing `pending` apart from `connected` is
      // that this sentence is allowed to say so.
      return org
        ? `Waiting for an admin at ${org} to approve Varic — nothing can push yet.`
        : 'Waiting for an admin to approve Varic — nothing can push yet.'
    case 'stored':
      // Says the true thing and promises nothing. "Not checked yet" here would be a wait
      // for an event that cannot happen — this plane has no vendor check for the credential.
      return 'Saved — no check for this one'
    case 'checking':
      return 'Checking…'
    case 'valid':
      return ago ? `Working — checked ${ago}` : 'Working'
    case 'expired':
      // It says what happened, not what the vendor returned. The user's next move is to sign
      // in again with the SAME account — a sentence quoting an HTTP status would send them
      // looking for a different token, which is the wrong fix for the right account.
      return 'Needs you to sign in again — the grant expired'
    case 'invalid':
      return ago
        ? `Rejected — ${error || 'the vendor refused it'} · checked ${ago}`
        : `Rejected — ${error || 'the vendor refused it'}`
  }
}
/**
 * A row that breaks out of the quiet list onto its own tinted ground. ONLY A REJECTION.
 *
 * It used to be `unset || unchecked || invalid`, and on a brand-new project that painted
 * every identity amber: two warning-coloured cards telling a user who has just created a
 * project that they have not finished creating it. The screen has exactly one alarm and it
 * was being spent on the least surprising fact about the most common state.
 *
 * `unset` and `unchecked` are not failures. Nobody refused anything — a slot is empty, or a
 * secret has not been asked about yet — and both say so in their own sentence, in their own
 * row, without a colour. A REJECTION is different in kind: a credential this project is
 * relying on has been refused by the vendor, and that is worth interrupting for.
 *
 * A row in flight keeps whatever shape it already had, so a Check now cannot make the layout
 * jump under the pointer that pressed it.
 */
export function needsAttention(state: ValidationState): boolean {
  return state === 'invalid'
}

/**
 * THE ONE OBVIOUS NEXT ACTION for a row, promoted out of the kebab — or null.
 *
 * The rule, and it is a rule rather than a list: **when a state has exactly one obvious next
 * action, that action is an inline button.** The kebab is for the actions a healthy row still
 * offers (Replace, Turn off, Remove) — things a user goes looking for. A remedy is something
 * the screen is asking them to do, and burying it one click deep is how R314 happened: a
 * diagnosis whose fix existed on no screen.
 *
 * `variant` is NEVER `solid`. `soleSolidButton` guarantees exactly one filled control on the
 * screen, and a list of N rows each carrying one would break that invariant N times over —
 * which is the screen quietly going back to what it was. The mock draws `Reconnect` as solid;
 * the mock is wrong about this and the invariant wins.
 *
 * `checking` gets no remedy: a row with a request in flight must not offer the button that
 * started it.
 */
export interface Remedy {
  label: string
  /** Which handler the row wires it to. */
  action: 'check' | 'reconnect' | 'enable'
  variant: 'outline' | 'ghost'
}

export function remedyFor(state: ValidationState, enabled = true): Remedy | null {
  // OFF OUTRANKS EVERY VERDICT. A turned-off connection is not being spent, so whatever the
  // vendor last said about it is not the thing to act on — turning it back on is.
  if (!enabled) return { label: 'Turn on', action: 'enable', variant: 'outline' }
  if (state === 'unchecked') return { label: 'Check now', action: 'check', variant: 'outline' }
  if (state === 'expired') return { label: 'Reconnect', action: 'reconnect', variant: 'outline' }
  return null
}

/**
 * The whole verdict a row renders: one sentence, its colour, and the one remedy.
 *
 * It exists so the sentence and the button cannot disagree. They were computed in two places
 * and a row could say "the grant expired" beside a button offering to check it again — the
 * check would run, fail the same way, and change nothing.
 *
 * A TURNED-OFF ROW SAYS SO INSTEAD OF ITS VERDICT, deliberately. `enabled` is a second axis,
 * so a disabled row still HAS a verdict — but "Rejected" on a connection nothing is spending
 * is an alarm about a thing that cannot happen, and the row's one sentence slot goes to the
 * fact that actually governs it.
 */
export interface RowVerdict {
  sentence: string
  color: string
  remedy: Remedy | null
  /** The row is drawn back, not the mark. See `RowLine`. */
  dimmed: boolean
}

export function rowVerdict(input: {
  state: ValidationState
  enabled?: boolean
  /** No card claims this row — a vendor that was cut, or a database engine with no driver.
   *  Nothing can spend it, so its one sentence names the one thing to do. */
  unsupported?: boolean
  error?: string
  validatedAt?: string | null
  now?: number
}): RowVerdict {
  const { state, enabled = true, unsupported = false, error = '', validatedAt = null, now = Date.now() } = input
  if (unsupported) {
    // Amber, not red: nothing was refused, there is simply something for the user to do.
    return { sentence: 'Not supported — remove it', color: 'warning.solid', remedy: null, dimmed: false }
  }
  if (!enabled) {
    return {
      sentence: "Turned off — settings kept, steps can't use it",
      color: 'fg.muted',
      remedy: remedyFor(state, false),
      dimmed: true,
    }
  }
  return {
    sentence: statusLabel(state, { error, validatedAt, now }),
    color: SENTENCE_COLOR[state],
    remedy: remedyFor(state, true),
    dimmed: false,
  }
}
/**
 * What to say after a save when the vendor was NOT asked. Two different silences, and
 * telling a user their Postgres password "has not been checked yet" is a promise of a check
 * that no version of this product is going to deliver.
 */
export function savedNote(state: ValidationState): string {
  return state === 'stored'
    ? 'There is no check for this one.'
    : 'It has not been checked yet.'
}
