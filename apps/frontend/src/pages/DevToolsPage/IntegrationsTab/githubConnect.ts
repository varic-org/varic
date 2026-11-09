// What the GitHub identity row SAYS and OFFERS, decided in plain functions.
//
// A REACT-FREE LEAF, for the same reason `credentialState.ts` is one: every answer here is
// invisible when it is wrong. Two of them are worse than invisible:
//
//   1. A `pending` grant drawn as connected. GitHub creates NO installation and mints NO
//      token when a non-admin requests an org install, so a row reading "Working" over that
//      state is a promise the runner discovers is false at clone time (plan §8 R-1). It is
//      the single claim this file exists to make impossible, and the test says so by name.
//   2. A working project credential buried under an account-level wait. The two facts come
//      from different records — the project's `Connection` and the user's `GitHubAccount` —
//      and whichever one this file consults FIRST is what the user is told. Get the order
//      wrong and someone who pasted a PAT that works is told nothing can push.
//
// Run: npm test -w apps/frontend  (test/github_connect.test.mjs)
import type { GitHubGrant } from '../../../services/githubTypes'
import { statusLabel } from './credentialState'
import type { ValidationState } from './credentialState'

/**
 * The row's state. Every `ValidationState` plus the two that belong to a BROWSER ROUND TRIP
 * rather than to a credential: nothing has been stored or refused while one is open.
 *
 * They are not in `ValidationState` because they are not colours the shared map owes an
 * answer for — both render muted, and `githubCopy` returns the colour state to use.
 */
export type GitHubRowState =
  | ValidationState
  | 'connecting'
  | 'abandoned'
  | 'incomplete'
  /** A LOCAL project on a shell with NO varic.ai session. The grant belongs to the account,
   *  so one-click cannot work and never will until they sign in — and the row must say so
   *  instead of offering a Connect button whose only possible answer is a 409. Paste is the
   *  road that still works, so it becomes the row's own control rather than a kebab item. */
  | 'signed_out'

export interface GitHubRowInput {
  /** The ACCOUNT grant, as `GET /github/repos/` serves it. `null` means we could not read
   *  it — a local project's 409, an offline backend — and is never read as `unset`. */
  grant: GitHubGrant | null
  /** This PROJECT's own connection row state, from `recordState`. */
  record: ValidationState
  /** A consent round trip we opened is still out. */
  connecting: boolean
  /** One we opened never came back. */
  abandoned: boolean
  /** No varic.ai session, so the account-level grant is unreachable. `undefined` while the
   *  probe is unresolved — NOT the same as signed out, and reading it as one would flash a
   *  "sign in" row at every signed-in user on every load. */
  signedOut?: boolean
  /** A vendor check is in flight. */
  checking: boolean
}

/**
 * THE ORDER IS THE DESIGN.
 *
 * `checking` and `connecting` first because they describe something happening right now, and
 * a row that reported a stale verdict while its own request was in flight would flicker
 * between two truths under the pointer that pressed it.
 *
 * Then the PROJECT's record, before the account grant, in both directions:
 *
 * - A refused credential outranks everything settled. It is the only state where something
 *   this project relies on is being spent and failing.
 * - A WORKING credential outranks a pending grant. The two live in different records: a
 *   project can hold a pasted PAT that pushes fine while the same human waits on an org
 *   admin for a second, one-click identity. "Nothing can push yet" would be false, and it
 *   is the kind of false that makes a user go and re-paste a token that already works.
 *
 * `revoked` is folded into `invalid` rather than given a row of its own — GitHub taking the
 * grant back IS the vendor refusing the credential, and the row grammar already has exactly
 * one shape for that. It only applies when this project HAS a record: a revoked account with
 * no row here has nothing to reject, and the honest state is `unset`.
 *
 * `incomplete` IS NOT FOLDED ANYWHERE, and that is the 2026-09-09 change. It used to fall
 * through to `unset` — a grant with a working token, drawn "Not connected", offering `Connect
 * GitHub`, which now goes to the authorize page and comes back `incomplete` again. A button
 * that returns the row to the state it was already in is the dead end one screen inward, so
 * the state gets its own row and its own action: finish the install.
 */
export function githubRowState(i: GitHubRowInput): GitHubRowState {
  if (i.checking) return 'checking'
  if (i.connecting) return 'connecting'
  if (i.record === 'invalid') return 'invalid'
  if (i.grant === 'revoked' && i.record !== 'unset') return 'invalid'
  if (i.record === 'valid') return 'valid'
  if (i.grant === 'pending') return 'pending'
  // BELOW `valid`, for the reason the whole ordering exists: a project whose own credential
  // pushes is not told to go and finish something on github.com. Above `abandoned` and above
  // the record, because an unfinished install is the one thing there is an action for.
  if (i.grant === 'incomplete') return 'incomplete'
  if (i.abandoned) return 'abandoned'
  if (i.record !== 'unset') return i.record
  // LAST, and below every record state, because it is a fact about ONE-CLICK rather than
  // about this project's credential. A local project whose pasted PAT pushes fine is not
  // told to go and sign in to varic.ai — that would be the "working credential buried under
  // an account-level wait" defect wearing a different hat.
  if (i.signedOut) return 'signed_out'
  return 'unset'
}

export interface GitHubCopyInput {
  /** What the credential is FOR, from the catalog. Shown only before any verdict. */
  blurb: string
  /** `@login` of the connected account, served by `GET /github/repos/` off the stored
   *  `GitHubAccount` row — never guessed from a repo owner, which an org installation would
   *  get wrong. '' degrades the suffix out. */
  login?: string
  /** The organisation awaiting approval, and NOTHING EVER PASSES IT: GitHub's
   *  `setup_action=request` redirect carries no account, no login and no request id, and the
   *  installation whose account could be read is what does not exist until an admin
   *  approves. The named branch stays because that is where the org lands the day GitHub
   *  sends one; until then the generic sentence is the true one. */
  org?: string
  /** The vendor's own words for a rejection. */
  error?: string
  validatedAt?: string | null
  now?: number
}

export interface GitHubCopy {
  /** Appended after the title as ` · <suffix>`, or '' for none. */
  titleSuffix: string
  /** THE ONE status sentence. There is never a second. */
  sentence: string
  /** Which `SENTENCE_COLOR` entry it wears. The two round-trip states borrow `unset`'s
   *  muted grey: nothing has been refused and nothing has been earned. */
  sentenceState: ValidationState
  /** The expansion lane under the row — where extra explanation goes, because a row has
   *  exactly one slot for one sentence and this is not it. '' for none. */
  lane: string
}

export function githubCopy(state: GitHubRowState, input: GitHubCopyInput): GitHubCopy {
  const { blurb, login = '', org = '', error = '', validatedAt = null, now } = input
  const stamps = { error, validatedAt, now, org }
  switch (state) {
    case 'unset':
      return { titleSuffix: '', sentence: blurb, sentenceState: 'unset', lane: '' }
    case 'connecting':
      return {
        titleSuffix: '',
        sentence: 'Waiting for GitHub in your browser…',
        sentenceState: 'unset',
        // Says what to do AND that we are watching for it, because on desktop the consent
        // screen is in a different application and nothing about this window suggests it
        // will notice on its own. It does.
        //
        // THE ACCOUNT SENTENCE IS AN HONESTY DEBT, not decoration. GitHub's authorize page
        // acts as whoever is signed in to github.com in that browser and there is no
        // `prompt=select_account` to force a picker, so "connect a different account" is
        // something only the user can do, on GitHub's side. Saying so here — where they are
        // looking at that very page — is the only place it is useful, and it is one clause
        // rather than a permanent line on every unconnected row.
        lane: 'Finish in your browser, then come back — this page updates on its own. '
          + 'GitHub connects whichever account you’re signed in to there.',
      }
    case 'signed_out':
      return {
        titleSuffix: '',
        // ONE SENTENCE, and it names the road that works FIRST. A local-only user who never
        // signs in to varic.ai is a supported user, not a lapsed one, so this reads as a
        // choice between two lanes rather than as a warning about a missing account.
        sentence: 'Add a token, or sign in to varic.ai to connect in one click.',
        // Muted. Nothing is wrong: no credential has been refused and none is overdue.
        sentenceState: 'unset',
        lane: '',
      }
    case 'abandoned':
      return {
        titleSuffix: '',
        // MUTED, not danger. Nobody refused anything; a tab was closed. Painting an
        // abandoned consent red is the same accusation `unchecked` was fixed for.
        sentence: 'Didn’t finish — the browser never came back.',
        sentenceState: 'unset',
        lane: '',
      }
    case 'pending':
      return {
        titleSuffix: org,
        sentence: statusLabel('pending', stamps),
        sentenceState: 'pending',
        // NOT "we'll pick it up automatically". Nothing pushes an approval to us — there is
        // no `installation` webhook — so what actually happens is that every READ of
        // `/github/repos/` re-asks GitHub whether an installation exists yet
        // (`_promote_pending`). That makes this row and `Check again` true, and the old
        // sentence a promise about a background job nobody wrote.
        lane: org
          ? `An owner of ${org} has to approve it. We re-check with GitHub every time you open this — or press Check again.`
          : 'An owner of that organisation has to approve it. We re-check with GitHub every time you open this — or press Check again.',
      }
    case 'incomplete':
      return {
        titleSuffix: login ? `@${login}` : '',
        // BOTH HALVES, because either one alone is false. The token works, so "Not connected"
        // is wrong; no installation exists, so "Working" is wrong and a repository picked
        // under it is one `link-repo` then refuses.
        sentence: 'Connected — Varic can’t see any repositories yet.',
        // The same amber `pending` and `unchecked` wear: a to-do with nothing refused.
        sentenceState: 'pending',
        lane: 'Choose which repositories Varic can use on GitHub — until then it can push '
          + 'with your identity but can’t list anything to pick from.',
      }
    case 'valid':
      return {
        titleSuffix: login ? `@${login}` : '',
        sentence: statusLabel('valid', stamps),
        sentenceState: 'valid',
        lane: '',
      }
    default:
      // `invalid`, `unchecked`, `stored`, `checking` — all already have one right sentence in
      // the shared vocabulary, and restating them here would be a second copy that drifts.
      return {
        titleSuffix: '',
        sentence: statusLabel(state, stamps),
        sentenceState: state,
        lane: '',
      }
  }
}

export interface GitHubActions {
  /** The row's ONE inline control, or null when the kebab carries everything. */
  primary:
    | 'Connect GitHub' | 'Cancel' | 'Check again' | 'Try again' | 'Fix'
    /** Opens the App's INSTALL page, not the authorize page — the only place on github.com
     *  where repository access is granted, and the only exit from `incomplete`. */
    | 'Choose repositories'
    /** The grant ENDED — same account, new authorization. Distinct from `Connect GitHub`,
     *  which is for a project that has never connected one: offering that beside "the grant
     *  expired" sends someone to set up an integration they already have. */
    | 'Reconnect'
    | null
  /**
   * `Use a token instead`, BESIDE the primary as an equal.
   *
   * Only in the failure lane, and that is the whole of the paste-is-a-peer rule made
   * mechanical (`components/ProviderConnections/index.tsx:9`). At rest, one-click is the
   * better path and paste is demoted into the kebab; the moment one-click has demonstrably
   * not worked, the two are peers — on some platforms paste is the only path there is.
   */
  token: boolean
  kebab: boolean
}

/**
 * THE OAUTH START WAS REFUSED BECAUSE THIS SERVER HAS NO GITHUB APP — the backend's 503
 * (`api_workflow_github_oauth.py`), recognised by the one sentence all three of its causes
 * open with. The hook hands over the server's words, not the status, so the words are the key.
 */
export function oauthUnconfigured(error: string): boolean {
  return error.startsWith('GitHub OAuth is not configured')
}

/** Shown in place of the server's sentence, which names env vars an operator sets, not a
 *  user. It names the road that works, the way Slack's 503 does (`SlackInstall.tsx`). */
export const OAUTH_UNCONFIGURED =
  'GitHub sign-in isn’t configured on this server — use a personal access token instead.'

/** The same refusal from the backend inside the desktop app: there is no server for anyone
 *  to configure, so it names what is true of this computer and the road that works. */
export const OAUTH_NOT_HERE =
  'One-click GitHub sign-in isn’t available on this computer yet — paste a personal access token instead.'

/** The primaries that open `oauth/start/`, and so can only 503 on a box with no GitHub App. */
const ONE_CLICK = new Set<GitHubActions['primary']>(
  ['Connect GitHub', 'Fix', 'Try again', 'Reconnect', 'Choose repositories'])

/**
 * `oauthOff`: one-click has DEMONSTRABLY not worked — the server said it never can. That is the
 * paste-is-a-peer rule's failure lane at its limit, the `signed_out` shape: the one-click button
 * goes (a second press is the same 503) and the token lane IS the row's control. Every state
 * keeps its own sentence; only the offer changes.
 */
export function githubActions(state: GitHubRowState, oauthOff = false): GitHubActions {
  const acts = actionsFor(state)
  return oauthOff && ONE_CLICK.has(acts.primary) ? { ...acts, primary: null, token: true } : acts
}

function actionsFor(state: GitHubRowState): GitHubActions {
  switch (state) {
    case 'connecting':
      // A single way out, and no kebab: every item behind it acts on a credential this
      // round trip has not produced yet.
      return { primary: 'Cancel', token: false, kebab: false }
    case 'abandoned':
      return { primary: 'Try again', token: true, kebab: false }
    case 'signed_out':
      // NO PRIMARY, because the only one there could be is `Connect GitHub` and it can only
      // 409 here. `Use a token instead` is promoted out of the kebab to be the row's control:
      // the paste lane is not a fallback behind a broken button, it is the whole of what this
      // user can do, and the kebab is dropped so the one action is not also duplicated in it.
      return { primary: null, token: true, kebab: false }
    case 'pending':
      return { primary: 'Check again', token: false, kebab: true }
    case 'incomplete':
      // NOT `Connect GitHub`, which is what this state used to offer by falling through to
      // `unset`: authorize would succeed and land right back here, forever. The install page
      // is the one that can change the answer.
      return { primary: 'Choose repositories', token: false, kebab: true }
    case 'expired':
      // RECONNECT, NOT `Connect GitHub`, which is what this state used to get by falling
      // through to the default. The row says *"Needs you to sign in again — the grant
      // expired"*, and `Connect GitHub` beside that sentence reads as though nothing is
      // connected — it sends someone to set up an integration they already have.
      //
      // `token: true` because a paste is a real alternative here: the grant that ended may be
      // an account-level one this user cannot renew, and a PAT is the road that still works.
      //
      // Not `solid` by this table's own rule — the fill is arbitrated by `soleSolidButton`,
      // and an expired grant is a to-do rather than the thing that is wrong.
      return { primary: 'Reconnect', token: true, kebab: true }
    case 'invalid':
      // The screen's one fill, arbitrated by `soleSolidButton`, goes to the one thing that
      // is actually wrong.
      return { primary: 'Fix', token: false, kebab: true }
    case 'valid':
      // NOTHING INLINE. A settled identity is quiet type on a hairline; everything you
      // could do to it is a deliberate act behind the kebab.
      return { primary: null, token: false, kebab: true }
    case 'checking':
      return { primary: null, token: false, kebab: true }
    default:
      // `unset`, and a pasted PAT nobody has asked about (`unchecked` / `stored`): the
      // one-click upgrade is the offer either way.
      return { primary: 'Connect GitHub', token: false, kebab: true }
  }
}

/**
 * The kebab's items, in order. Named rather than rendered so the omissions are testable —
 * an item that 400s, or a `Change repositories…` over a grant that lists none.
 *
 * THE TWO DESTRUCTIVE ITEMS ARE DIFFERENT ACTS ON DIFFERENT RECORDS, and collapsing them is
 * what shipped a Disconnect that did not disconnect:
 *
 * - `remove` — this PROJECT stops using GitHub (`PUT /credentials/ {clear:['github']}`).
 * - `disconnect` — the ACCOUNT's grant is destroyed, along with every project's copy of its
 *   token (`POST /github/disconnect/`). The only user-reachable delete for the stored token.
 *
 * One item did the first while its confirm dialog described the second: the other projects
 * went on pushing under the same identity, and the encrypted token stayed on the server.
 *
 * `install` IS HOW A CONNECTED USER ADDS AN ORGANISATION, and it needs no new state to be.
 * A GitHub App is installed per account, the listing now spans every installation a grant
 * reaches, and the install page is where an installation is added — so adding an org is
 * literally the door `incomplete` already offers, opened from a row that is already working.
 * Without it a fully connected user had nowhere to press: the install door existed only on
 * the one state they were no longer in. *"What if i want to connect to another org.. and one
 * org is already connected"* — this is the answer, and it is one menu item rather than a
 * second flow, because the round trip and the poll are the same ones.
 */
export type GitHubMenuItem = 'check' | 'repos' | 'install' | 'token' | 'remove' | 'disconnect'

/**
 * The SAME door as `install` above, offered a second time — under the open repository picker
 * rather than in the kebab. Not symmetry with the wizard, and not a duplicate for its own sake:
 *
 * - `Add another organization…` is named for an ORGANISATION and does not say "repository", so
 *   somebody whose missing repo lives in an org that is already installed has no reason to read
 *   it as the answer.
 * - The kebab is the door for a row AT REST. This miss is discovered at the LIST, with the
 *   picker open, and an answer that requires cancelling the picker to go and find it is the
 *   dead end one screen over.
 *
 * A second copy of the wizard's string (`ProjectModal/githubStatus.ts`), the way this file
 * already holds a second copy of the `connecting` lane — the two leaves answer to different
 * records and must not become one function. `github_manage_repos.test.mjs` keeps them equal.
 */
export const MANAGE_REPOS = 'Grant access to another repository…'

export interface GitHubMenuInput {
  /** The plane serving this row can ask the vendor about a stored secret. */
  canCheck: boolean
  /** The account grant is LIVE — `connected`, so it lists repositories. */
  granted: boolean
  /** An account grant EXISTS at all (`connected`, `pending`, `revoked`, `incomplete`). Not
   *  the same question as `granted`: a pending grant has nothing to list and is still
   *  something to disconnect. */
  account: boolean
  /** THIS project's own connection state, from `recordState` — not the merged row state. It
   *  is the only honest answer to "is there a row here to remove or to ask about": a pending
   *  account grant over a project holding nothing makes the merged state `pending` while the
   *  project itself has nothing to destroy. */
  record: ValidationState
}

export function githubMenu(state: GitHubRowState, opts: GitHubMenuInput): GitHubMenuItem[] {
  if (!githubActions(state).kebab) return []
  const items: GitHubMenuItem[] = []
  // `can_check` is SERVED by the plane that would do the asking, and a slot with no record
  // cannot be checked at all — `check()` returns early on one, so the item would do nothing.
  if (opts.canCheck && opts.record !== 'unset') items.push('check')
  // Only a LIVE grant has repositories to change. Offering it on a pending or unread grant
  // opens a picker that can only say "no repositories match".
  //
  // `install` rides with it, on the same condition and directly after it, because the two are
  // the same sentence at two scopes: change which repositories of the accounts you already
  // added, or add another account. A pending grant is excluded from both — the thing it is
  // waiting on is an admin, and a second install request would not shorten that wait. An
  // `incomplete` grant is excluded because its install door is already the row's own button.
  if (opts.granted) items.push('repos', 'install')
  items.push('token')
  if (opts.record !== 'unset') items.push('remove')
  if (opts.account) items.push('disconnect')
  return items
}

/**
 * What the Disconnect confirmation SAYS, which is the part that was false.
 *
 * The dialog it replaces was `RemoveConfirm`: *"Remove GitHub? The secret is deleted — you
 * would have to paste it again."* Read over a grant shared by several projects, every clause
 * of that is wrong — the secret was not deleted, the other projects kept pushing, and pasting
 * is not what you would do to get it back.
 *
 * IT NAMES THE ACCOUNT NOW, because a person may hold several (D2) and this destroys ONE. The
 * old sentence — *"deleted for your whole account"* — was true when a user had a single grant
 * and is a lie the moment they have two: it promises the work identity goes with the personal
 * one. `@login` is what the row above already displays, so the dialog and the row agree about
 * which identity is on screen.
 *
 * `linked` is SERVED (`GET /github/repos/` → `linked_projects`), and it is the blast radius
 * that is genuinely wider than this project: every project holding a copy of THIS grant. The
 * browser cannot count it — it sees the project it is on and knows nothing about the user's
 * others, which is exactly why the old copy could be written at all.
 */
export function disconnectConfirm(login: string, linked: number): string {
  const who = login ? `Disconnect @${login}?` : 'Disconnect this GitHub connection?'
  const scope = linked === 0
    ? 'No project is using it.'
    : `${linked} ${linked === 1 ? 'project loses' : 'projects lose'} GitHub access.`
  return `${who} This GitHub connection and every project's copy of it are deleted. ${scope}`
}
