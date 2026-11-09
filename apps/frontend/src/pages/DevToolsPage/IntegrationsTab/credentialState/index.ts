// The three-state validation vocabulary, the record that ACTS, and the arbitration that
// keeps exactly one solid button on the screen.
//
// A REACT-FREE LEAF ON PURPOSE. Everything here is a place a wrong answer is invisible:
// "not checked yet" painted as danger accuses a token nobody has asked about; the wrong
// acting row names the credential the user was told had lost; a second solid button is
// the screen quietly going back to what it was. None of it renders differently when it is
// wrong, so it is answered in plain functions a `node --test` file executes.
//
// THE RECORD ONLY. What a row SAYS and how it is painted is `./verdict`, re-exported whole
// below so that `from './credentialState'` keeps naming one surface.
//
// Run: npm test -w apps/frontend  (test/credential_state.test.mjs)
import type { Connection } from '../../../../services/connectionTypes'
import { REGISTRY } from '../../../../providers/registry'
import type { CredentialStatus } from '../../../../services/devtoolsService'
import { drawnState, needsAttention } from './verdict'
import type { ValidationState } from './verdict'

export * from './verdict'

/** The two slots the credentials endpoint knows — `PUT /credentials/ {clear}` on both
 *  planes (`web_credentials._CLEARABLE`, `credresolve.WRITABLE`) and the status body's two
 *  pairs of stamps. Every other slot is a plain connection row: removed through the row's
 *  own endpoint, with no status to read for it. */
export const CLEARABLE: ReadonlySet<string> = new Set(['github', 'anthropic'])

/** What the credential STATUS says about a secret with no connection row of its own. On
 *  LOCAL that is the Claude subscription, whose bytes are sealed in the OS keychain; reading
 *  it is what stops a credential that is demonstrably acting from being drawn as "Not
 *  connected". GitHub always has a row on both planes. */
export interface LegacyCredential {
  set: boolean
  valid: boolean
  validatedAt: string | null
  error?: string
  /** Held where no vendor check exists: the row says `stored`, never `unchecked`. */
  stored?: boolean
}
/** The slots whose key ALSO lives on the project itself, and the vendor name it is filed
 *  under there (`provider_keys`; the project's own reported as `key_tails`). That map is what every
 *  run reads for these two vendors — tickets, chat and workflow steps, on both planes —
 *  and it is where the create dialog and the model picker save one. No connection row is
 *  written for it, so without this the slot said "Not connected" about a key in use and
 *  offered to add a second copy. */
export const PROJECT_KEY_VENDOR: Readonly<Record<string, string>> = Object.fromEntries(REGISTRY
  .filter(p => p.integration && p.id !== 'anthropic').map(p => [p.integration!, p.id]))

/** One of those two slots, resolved: where it writes, whether the project holds the key,
 *  and the connection row an older build wrote for it (`orphan`). */
export interface ProjectKeySlot {
  vendor: string
  held: boolean
  orphan: Connection | null
}
/**
 * THE ONE STORE for an OpenAI or Gemini key is the project's `provider_keys`, and this slot
 * reads and writes nothing else — null for every other slot.
 *
 * "Add key" on an EMPTY slot used to write a connection row, which no run, no picker and no
 * gate reads (`credentials_core/registry.py`: absent on purpose): the slot said "Saved" while
 * chat answered "No openai API key set". The project key was the store only once it was
 * already held. Now it always is, so the slot, the model picker, chat and tickets agree.
 *
 * A row such a save left behind (`orphan`) is NOT a saved key. It is never promoted to one
 * by a read-time fallback on the backend either: that would be a second store with a
 * precedence rule at every reader, which is the defect. The slot draws empty, says why
 * (`orphanKeyNote`), and the next save or remove deletes the row.
 */
export function projectKeySlot(
  key: string, status: CredentialStatus | null, row: Connection | null | undefined,
): ProjectKeySlot | null {
  const vendor = PROJECT_KEY_VENDOR[key]
  if (!vendor) return null
  return { vendor, held: Boolean(status?.key_tails?.[vendor]), orphan: row ?? null }
}
/** The one line under an empty slot whose key an older build saved where nothing reads it. */
export function orphanKeyNote(slot: ProjectKeySlot | null): string {
  return slot && !slot.held && slot.orphan
    ? 'An earlier version saved this key where nothing could use it. Add it again.'
    : ''
}
/**
 * One built from the project's credential STATUS, so a credential that is demonstrably
 * acting is never drawn as "Not connected".
 *
 * Beside the shape it produces rather than in the screen that renders it: both planes read
 * this off the same status the card reads, so GitHub agrees by construction, and the one
 * credential with no row of its own is the local Claude subscription, whose only evidence
 * is `subscription_set`.
 */
export function legacyFor(
  key: string, status: CredentialStatus | null, isLocal: boolean,
): LegacyCredential | null {
  if (!status) return null
  const vendor = PROJECT_KEY_VENDOR[key]
  if (vendor) {
    return status.key_tails?.[vendor]
      ? { set: true, valid: false, validatedAt: null, stored: true }
      : null
  }
  if (!CLEARABLE.has(key)) return null
  if (key === 'github') {
    return {
      set: status.github_set,
      valid: status.github_valid,
      validatedAt: status.github_validated_at,
      error: status.last_validation_error,
    }
  }
  return {
    set: status.anthropic_set || (isLocal && Boolean(status.subscription_set)),
    valid: status.anthropic_valid || (isLocal && Boolean(status.subscription_set)),
    validatedAt: status.anthropic_validated_at,
    error: status.last_validation_error,
  }
}
/** The stamps a validation pass leaves on the row it validated. */
export function stampsOf(row: Connection | null | undefined) {
  const cfg = row?.public_config ?? {}
  const error = typeof cfg.validation_error === 'string' ? cfg.validation_error : ''
  const validatedAt = typeof cfg.validated_at === 'string' ? cfg.validated_at : null
  const scopes = Array.isArray(cfg.token_scopes) ? cfg.token_scopes : []
  return { error, validatedAt, scopes }
}
/**
 * The state of the RECORD. Never `checking` — that is a render flag over an in-flight
 * request, not something a row can be.
 *
 * The asymmetry that used to be documented here — an unstamped CONNECTION is silence, not
 * failure — is still the rule, and it is no longer THIS file's rule. It lives in
 * `credentials_core.state`, where the run gate reads it too; the two used to hold it
 * separately and disagreed about exactly that row.
 */
export function recordState(
  row: Connection | null | undefined,
  legacy?: LegacyCredential | null,
): ValidationState {
  // SERVED, NOT RE-DERIVED. This function used to read the stamps itself, and cloud's
  // `_validation_state` read the same three keys separately — two implementations of one
  // rule, which disagreed about an unstamped row: the run gate spent it while this screen
  // called it unverified. `credentials_core.state` is the classifier now and both planes
  // hand over its answer, exactly as they do for `acts`.
  //
  // A row from a backend too old to send one is `unchecked`: "we were not told" is honestly
  // not-checked, and deriving a second opinion here is the thing being deleted.
  //
  // ONE READING ON TOP, and it is not a second opinion about the credential: a check that
  // never reached the vendor is drawn as not-asked (`drawnState`) — the row's own
  // `unreached` where the backend serves it, its sentence where it does not.
  if (row) return drawnState(row.state ?? 'unchecked', stampsOf(row).error, row.unreached)
  if (legacy?.set) {
    if (legacy.stored) return 'stored'
    // Never checked is `unchecked` in BOTH directions here. The legacy row carries one
    // shared `last_validation_error` for two secrets, so "not valid" alone cannot be
    // read as "this one was rejected" — only a stamp proves somebody asked.
    if (!legacy.validatedAt) return 'unchecked'
    return legacy.valid ? 'valid' : drawnState('invalid', legacy.error)
  }
  return 'unset'
}
// ── which row acts ───────────────────────────────────────────────────────────────
//
// NOTHING HERE. `ConnectionRow.acts` is served by both planes, computed from
// `credentials_core.preference_key` itself, and the consumer is one `.find` in index.tsx.
//
// There WAS a function here that re-derived it from the same three rules, and it was
// wrong in the way this package was written to prevent. Its creation-order tiebreak was
// the position of the row in the response, and cloud's `list_connections` serves
// `Connection.Meta.ordering` = `['integration', 'name']` — so between two connections a
// user made by hand, preference was ALPHABETICAL and renaming one silently changed which
// credential this screen told them was spending their money. That is the identical bug
// `credresolve/store.py` was fixed for earlier in this same change, re-derived
// independently in a second language a few days later.
//
// The comment on it asserted the property that would have made it safe — "creation order
// (list order, which both planes serve by id)" — and was simply wrong about cloud. A
// mirror that documents its own safety condition and is mistaken about it is worse than
// no comment: it answers the reviewer's question before they think to check.
/**
 * WHETHER A RUN MAY SPEND THIS ROW, read defensively.
 *
 * `Connection.enabled` is typed as required, and at runtime it is not: a row served by an
 * orchestrator older than the column arrives without it. `undefined` must mean ON — that is the
 * column's default on both planes, and it is what every row did before the field existed.
 *
 * Reading `row.enabled` directly is the trap. `c.enabled && …` is falsy on `undefined`, so an
 * older backend would silently stop promoting REJECTED rows onto their tinted ground and would
 * hide `Check now` on every row — a feature degrading two other features by omission. Same
 * convention as `recordState`'s `row.state ?? 'unchecked'`: "we were not told" is answered once,
 * explicitly, in the leaf.
 */
export function isEnabled(row: Connection | null | undefined): boolean {
  return row?.enabled !== false
}

export interface ConflictPair {
  integration: string
  winner: Connection
  loser: Connection
}
/**
 * The one unresolved conflict to state, or null. The LOSER is the row that carries the
 * record (`conflict` + `conflict_winner_id` + `was_effective`), so it is the row the
 * resolve call is addressed to — the winner has nothing on it to find its partner by.
 *
 * A record whose named winner is gone is NOT a conflict: somebody deleted the row by
 * hand, and there is no longer a choice to offer.
 */
export function findConflict(conns: Connection[]): ConflictPair | null {
  for (const loser of conns) {
    if (loser.public_config.conflict !== true) continue
    const winnerId = loser.public_config.conflict_winner_id
    if (typeof winnerId !== 'number') continue
    const winner = conns.find(c => c.id === winnerId && c.integration === loser.integration)
    if (winner) return { integration: loser.integration, winner, loser }
  }
  return null
}
// ── exactly one solid button ──────────────────────────────────────────────────────

export type SolidButton =
  | { kind: 'keep' }
  | { kind: 'connect'; slot: string }
  | { kind: 'save'; slot: string }
  | null

export interface SlotView {
  id: string
  state: ValidationState
  formOpen: boolean
}

/**
 * WHEN NOTHING NEEDS ATTENTION THERE IS NO SOLID BUTTON ON THE SCREEN AT ALL. That is
 * the whole elegance lever: a settled project's Integrations tab is quiet type on a
 * hairline, and the single filled control is always the one thing worth doing next.
 *
 * Priority, and the reason for it: an unresolved conflict outranks everything because it
 * is the only state where two credentials are live and one is about to be destroyed; a
 * REJECTED identity outranks an open form because the form is a thing the user opened and
 * can see, while the refused credential is something being spent right now and failing.
 * `Browse connections` is deliberately not in this list — it is never the answer to "what
 * is wrong", so it never earns the fill.
 *
 * AN EMPTY SLOT NO LONGER EARNS IT EITHER, and that is the 2026-09-08 change. `unset` used
 * to rank beside `invalid`, so a project created ten seconds ago opened with a filled button
 * shouting at it. Nothing is wrong with a project that has not been set up yet; the fill is
 * for a thing that is wrong, and for the commit you are in the middle of making (Save and
 * check). The locked mock says the same in pixels: every action in its empty state is an
 * outline button, and its only fills are `Fix` on a rejected row and `Save and check`.
 */
export function soleSolidButton(slots: SlotView[], hasUnresolvedConflict: boolean): SolidButton {
  if (hasUnresolvedConflict) return { kind: 'keep' }
  const broken = slots.find(s => !s.formOpen && s.state === 'invalid')
  if (broken) return { kind: 'connect', slot: broken.id }
  const open = slots.find(s => s.formOpen)
  if (open) return { kind: 'save', slot: open.id }
  return null
}
// ── quiet lines vs promoted cards ─────────────────────────────────────────────────

export interface QuietRun<T> {
  key: string
  quiet: boolean
  items: T[]
}

/**
 * Group slots into runs of CONSECUTIVE quiet ones, preserving source order.
 *
 * A healthy identity is a line in one shared bordered container; a slot that needs
 * attention, or whose form is open, is a card on its own ground. Grouping only ADJACENT
 * quiet slots is what keeps the reading order stable — reordering so the containers
 * merge would move GitHub under Claude the moment one of them was fixed, and a list that
 * rearranges itself when you succeed is worse than two containers.
 *
 * A TURNED-OFF ROW IS QUIET whatever the vendor last said about it (`enabled === false`).
 * Nothing is spending it, so a rejection on it is an alarm about something that cannot
 * happen — `ConnectionsList`'s rule, held here too now that connection rows share the
 * identity container under Used by varic. A slot has no `enabled` and is never off.
 */
export function quietRuns<T extends { state: ValidationState; formOpen: boolean; enabled?: boolean }>(
  slots: T[],
): Array<QuietRun<T>> {
  const runs: Array<QuietRun<T>> = []
  slots.forEach((s, i) => {
    const quiet = s.enabled === false || (!needsAttention(s.state) && !s.formOpen)
    const last = runs[runs.length - 1]
    if (last && last.quiet === quiet) last.items.push(s)
    else runs.push({ key: `${quiet ? 'quiet' : 'card'}-${i}`, quiet, items: [s] })
  })
  return runs
}
// ── what this screen is actually able to DO to a slot ────────────────────────────

export interface SlotPolicy {
  /** May we revoke it from here? */
  canRemove: boolean
  // NO `canCheck`, and its absence is the 2026-09-08 change. "Can the vendor be asked about
  // this credential" is `Connection.can_check`, served by the plane that would have to do
  // the asking — it was answered here for the two identity slots and NOWHERE for the ~20
  // catalog connections, which is how `Check now` came to be offered on rows where it could
  // only 400. One answer, from the side that knows.

  // NO `reason` FIELD, and its absence is the point. It used to carry "Sealed in this Mac's
  // keychain — sign out in Claude to revoke it.", rendered under the row, and it was cut
  // on sight: a row states what the credential is FOR, in one short line, and
  // offers one action. It never explains where the secret lives or how the mechanism works.
  // The reasoning did not vanish — it is the docstring on `slotPolicy` below, which is where
  // the next reader needs it and the user never did.
}

/**
 * WHETHER A REMOVE HERE REACHES ANYTHING.
 *
 * A LOCAL Claude row is the SUBSCRIPTION, whose bytes are sealed in the OS keychain and
 * arrive through the `VARIC_ORCH_OAUTH_TOKENS` spawn seam, and `PUT /credentials/ {clear:
 * ['anthropic']}` blanks `Project.anthropic_key` — the metered API key, a different
 * credential — while the orchestrator would refill itself from the seam at the next boot
 * regardless. A Remove that appears to revoke and does not is strictly worse than no Remove.
 *
 * Its twin question — whether the VENDOR can be asked about that row — used to be answered
 * here too, and correctly, for this one slot. It is `Connection.can_check` now: the plane
 * that would have to do the asking says so, for every row rather than for the two this
 * function knew about. Same 400, one answer.
 *
 * EVERYTHING ELSE IS PER-PROJECT ON BOTH PLANES. Local GitHub used to be the machine's one
 * sign-in, so a Remove here revoked it for every project on the Mac and the confirm had to
 * say so; the token is the project's own connection row now (2026-09-07), so there is no
 * blast radius left to warn about and the caveat is gone with it.
 */
export function slotPolicy(slot: string, isLocal: boolean): SlotPolicy {
  if (isLocal && slot === 'anthropic') {
    return { canRemove: false }
  }
  return { canRemove: true }
}
/** Which endpoint can ask the vendor about this identity right now. */
export type CheckDoor = 'connection' | 'project' | 'none'

/**
 * WHICH DOOR, never WHAT VERDICT. `recordState` above is deliberately served-not-derived —
 * `credentials_core.state` classifies and both planes hand the answer over. This function is
 * the other kind of question and the reason it may live here: not "is this credential good"
 * but "which route would find out", which is routing knowledge the client already holds (it
 * knows `isLocal`, and it knows which slot it is drawing).
 *
 * `can_check` stays the authority on checkability — it is served by
 * `credentials_core.validate.checkable` and this never second-guesses it. What it adds is the
 * ONE identity that is genuinely checkable through a different door: the LOCAL Claude
 * subscription. Its bytes are in the OS keychain, `POST /connections/{id}/validate/` refuses
 * it with a 400 by design (`unknown` cannot be squeezed into a two-state stamp), and the real
 * check is `POST /credentials/revalidate/` — the R234 probe that drives the CLI and stamps
 * what it hears.
 *
 * Before this, that credential had no reachable re-check at all: no row meant `check()`
 * returned early, a row meant `Check now` was greyed out on `can_check: false`, and the 400's
 * own advice named a control that existed on no screen. `unchecked` stopped being terminal in
 * the store (#648) and stayed terminal on the surface whenever the sign-in probe did not land.
 */
export function checkPath(
  row: Connection | null | undefined,
  opts: { key: string; isLocal: boolean; credentialSet: boolean },
): CheckDoor {
  if (row?.can_check) return 'connection'
  // Nothing stored is not a thing to ask about — the probe is a real, billable model call.
  if (opts.isLocal && opts.key === 'anthropic' && opts.credentialSet) return 'project'
  return 'none'
}
