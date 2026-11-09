// What the Integrations GitHub row says and offers — the two answers that are worse than
// invisible when they are wrong.
//
//   1. A PENDING GRANT DRAWN AS CONNECTED. GitHub creates no installation and mints no token
//      when a non-admin requests an org install, so a row reading "Working" over that state
//      is a promise the runner only discovers is false at clone time (plan §8 R-1). Nothing
//      fails, nothing logs, and the screen looks finished.
//   2. A WORKING CREDENTIAL BURIED UNDER AN ACCOUNT-LEVEL WAIT. The project's connection and
//      the user's grant are different records, and whichever this file consults first is what
//      the user is told. Get the order wrong and somebody whose pasted token pushes fine is
//      told nothing can push — and goes off to re-paste a credential that already works.
//
// A REACT-FREE LEAF pair executed for real (the `credential_live.test.mjs` pattern): esbuild
// strips the types, node's built-in runner runs the functions. Nothing here is a source
// assertion. `githubConnect` has one VALUE import — `statusLabel` — so both modules are
// written into one temp dir and the specifier is given the extension TS omits.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
import { compileDir } from '../test-support/ts_dir.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const read = (rel) => readFileSync(join(here, rel), 'utf8')
const { transformSync } = createRequire(import.meta.url)('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'github-connect-test-'))

const SRC = '../src/pages/DevToolsPage/IntegrationsTab/'
// THE DIRECTORY, not one file. `credentialState.ts` became `credentialState/` (the verdict
// this asserts on is in `verdict.ts` now, re-exported by the barrel), so this reads what
// `from './credentialState'` actually gives an app file. Loading the old single path is how
// a split silently leaves a suite testing what was left behind.
const CRED = compileDir(join(here, SRC, 'credentialState'))
const S = await import(join(CRED, 'index.mjs'))

// `githubConnect.ts` is NOT part of that family — it imports the barrel at runtime, so its
// specifier is pointed at the one just compiled rather than the family being built twice.
async function load(rel, name) {
  const file = join(outDir, name)
  const code = transformSync(read(rel), { loader: 'ts', format: 'esm' }).code
  writeFileSync(file, code.replace(
    /from ['"]\.\/credentialState['"]/g, `from '${join(CRED, 'index.mjs')}'`))
  return import(file)
}

const G = await load(`${SRC}githubConnect.ts`, 'githubConnect.mjs')

const NOW = Date.parse('2026-09-09T12:00:00Z')
const BLURB = 'Pushes branches and opens pull requests.'
const at = (mins) => new Date(NOW - mins * 60000).toISOString()

/** The resting row: nothing stored, no grant read, no round trip open. */
const input = (over = {}) => ({
  grant: null, record: 'unset', connecting: false, abandoned: false, checking: false, ...over,
})

// ── pending is its own state, and it is never connected ───────────────────────────

test('a PENDING grant never renders as connected, in state or in words', () => {
  const state = G.githubRowState(input({ grant: 'pending' }))
  assert.equal(state, 'pending')
  assert.notEqual(state, 'valid')
  const copy = G.githubCopy(state, { blurb: BLURB, now: NOW })
  assert.equal(copy.sentence, 'Waiting for an admin to approve Varic — nothing can push yet.')
  assert.match(copy.sentence, /nothing can push/,
    'the pending sentence stopped saying that nothing can push — a user cannot tell this '
    + 'apart from a connection that works')
  assert.equal(copy.sentenceState, 'pending')
})

test('pending WEARS THE EXISTING WARNING COLOUR — not a sixth colour, and not danger', () => {
  assert.equal(S.SENTENCE_COLOR.pending, 'warning.solid')
  assert.equal(S.SENTENCE_COLOR.pending, S.SENTENCE_COLOR.unchecked,
    'pending invented a colour of its own; this screen has five and they each mean something')
  assert.notEqual(S.SENTENCE_COLOR.pending, S.SENTENCE_COLOR.invalid,
    'a grant waiting on an admin is being painted as one the vendor refused')
})

test('pending earns NO brand colour and NO tinted ground', () => {
  // Colour is earned only by a vendor saying the credential works, and the screen's one
  // alarm is for a rejection — not for a wait on somebody else's button.
  assert.equal(S.markTone('pending'), 'muted')
  assert.equal(S.needsAttention('pending'), false)
})

test('the organisation is named when we know it, and the sentence still works when we do not', () => {
  // GitHub's `setup_action=request` redirect names no org — no account, no login, not even a
  // request id — so the UNKNOWN branch is the one that ships. The named one is where an org
  // lands the day GitHub sends one, and it stays tested so that day is a wiring change.
  const known = G.githubCopy('pending', { blurb: BLURB, org: 'acme-corp', now: NOW })
  assert.equal(known.sentence,
    'Waiting for an admin at acme-corp to approve Varic — nothing can push yet.')
  assert.equal(known.titleSuffix, 'acme-corp')
  assert.match(known.lane, /An owner of acme-corp has to approve it/)
  const unknown = G.githubCopy('pending', { blurb: BLURB, now: NOW })
  assert.equal(unknown.titleSuffix, '')
  assert.doesNotMatch(unknown.sentence, /undefined/)
  assert.doesNotMatch(unknown.lane, /undefined/)
})

// ── the order the two records are consulted in ────────────────────────────────────

test('a WORKING project credential outranks a pending account grant', () => {
  // Both are true at once: this project holds a PAT that pushes, and the same human is
  // waiting on an org admin for a one-click identity. "Nothing can push yet" would be false.
  const state = G.githubRowState(input({ grant: 'pending', record: 'valid' }))
  assert.equal(state, 'valid',
    'a project that can push was told it cannot, because an unrelated org request is open')
  assert.equal(
    G.githubCopy(state, { blurb: BLURB, validatedAt: at(2), now: NOW }).sentence,
    'Working — checked 2m ago',
  )
})

test('a REFUSED credential outranks everything settled', () => {
  for (const grant of [null, 'unset', 'pending', 'connected']) {
    assert.equal(G.githubRowState(input({ grant, record: 'invalid' })), 'invalid')
  }
})

test('a REVOKED grant is a rejection where there is a credential, and nothing where there is not', () => {
  // GitHub taking the grant back IS the vendor refusing the stored copy, so it reuses the one
  // shape the row grammar already has for that. With no row here there is nothing to reject,
  // and "Rejected" over a project that never had a credential is an accusation.
  assert.equal(G.githubRowState(input({ grant: 'revoked', record: 'valid' })), 'invalid')
  assert.equal(G.githubRowState(input({ grant: 'revoked', record: 'unset' })), 'unset')
})

test('an UNREADABLE grant is never read as "never connected"', () => {
  // null is a 409 from the local plane, an expired session, an offline backend. It leaves the
  // row exactly as the project's own record describes it.
  assert.equal(G.githubRowState(input({ grant: null, record: 'unchecked' })), 'unchecked')
  assert.equal(G.githubRowState(input({ grant: null, record: 'valid' })), 'valid')
})

test('what is happening RIGHT NOW outranks any stored verdict', () => {
  assert.equal(G.githubRowState(input({ record: 'valid', checking: true })), 'checking')
  assert.equal(G.githubRowState(input({ record: 'valid', connecting: true })), 'connecting')
  // An open round trip outranks the grant it is about to change, too.
  assert.equal(G.githubRowState(input({ grant: 'pending', connecting: true })), 'connecting')
})

test('an abandoned round trip is MUTED, never danger — a closed tab refused nothing', () => {
  const state = G.githubRowState(input({ abandoned: true }))
  assert.equal(state, 'abandoned')
  const copy = G.githubCopy(state, { blurb: BLURB, now: NOW })
  assert.equal(copy.sentence, 'Didn’t finish — the browser never came back.')
  assert.equal(copy.sentenceState, 'unset')
  assert.equal(S.SENTENCE_COLOR[copy.sentenceState], 'fg.muted')
})

// ── one sentence, and the right one ───────────────────────────────────────────────

test('before any verdict the row says what the credential is FOR; after one, the verdict', () => {
  assert.equal(G.githubCopy('unset', { blurb: BLURB, now: NOW }).sentence, BLURB)
  assert.equal(G.githubCopy('valid', { blurb: BLURB, now: NOW }).sentence, 'Working')
  assert.equal(
    G.githubCopy('invalid', { blurb: BLURB, error: 'Bad credentials', validatedAt: at(5), now: NOW }).sentence,
    'Rejected — Bad credentials · checked 5m ago',
  )
})

test('a working identity NAMES the account, which is the whole point of the suffix', () => {
  // The designer spec's connected row is `GitHub · @octocat`, and `GET /github/repos/`
  // serves `account_login` so it can be. The `@` belongs to this file, not to the wire — the
  // backend stores a bare login and a surface that printed one would read as a repo name.
  const named = G.githubCopy('valid', { blurb: BLURB, login: 'octocat', now: NOW })
  assert.equal(named.titleSuffix, '@octocat')
  // And it still holds when we have none: a callback whose `/user` lookup failed keeps the
  // grant and stores no login, so the row falls back to the title alone rather than `@`.
  assert.equal(G.githubCopy('valid', { blurb: BLURB, now: NOW }).titleSuffix, '')
  assert.equal(G.githubCopy('valid', { blurb: BLURB, login: '', now: NOW }).titleSuffix, '')
})

test('every state has exactly one sentence and a colour the shared map knows', () => {
  for (const state of ['unset', 'connecting', 'abandoned', 'pending', 'incomplete', 'valid', 'invalid', 'unchecked', 'stored', 'checking']) {
    const copy = G.githubCopy(state, { blurb: BLURB, now: NOW })
    assert.ok(copy.sentence.length > 0, `${state} has no sentence`)
    assert.ok(state in S.SENTENCE_COLOR || copy.sentenceState in S.SENTENCE_COLOR,
      `${state} renders a colour nothing defines`)
    assert.ok(S.SENTENCE_COLOR[copy.sentenceState], `${state} maps to an unknown colour state`)
  }
})

test('the connecting lane says we are watching, because nothing else on screen suggests it', () => {
  const copy = G.githubCopy('connecting', { blurb: BLURB, now: NOW })
  assert.equal(copy.sentence, 'Waiting for GitHub in your browser…')
  assert.match(copy.lane, /this page updates on its own/)
  // THE ONE HONEST SENTENCE ABOUT ACCOUNTS. GitHub's authorize page acts as whoever is
  // signed in to github.com in that browser and there is no `prompt=select_account`, so
  // "connect a different account" is only doable on GitHub's side. Saying it here is the
  // alternative to a picker we cannot build and must not fake.
  assert.match(copy.lane, /signed in to there/)
})

// ── incomplete: a grant that works and can list nothing ───────────────────────────

test('an INCOMPLETE grant is its own row and does not fall through to "Not connected"', () => {
  // It used to. `githubRowState` had no branch for it, so a token that pushes fine rendered
  // as unset, offering `Connect GitHub` — which goes to the AUTHORIZE page, re-authorizes an
  // already-authorized identity, and returns to this same state. A button whose only effect
  // is to reproduce the state it was pressed in is the same dead end, one screen inward.
  const state = G.githubRowState(input({ grant: 'incomplete' }))
  assert.equal(state, 'incomplete')
  assert.notEqual(state, 'unset')
})

test('incomplete says BOTH halves — the token works AND nothing can be listed', () => {
  const copy = G.githubCopy('incomplete', { blurb: BLURB, login: 'octocat', now: NOW })
  assert.match(copy.sentence, /Connected/, 'a working token is being called not-connected')
  assert.match(copy.sentence, /can’t see any repositories/,
    'incomplete is claiming a finished connection — a repo picked under it is one link-repo refuses')
  assert.equal(copy.titleSuffix, '@octocat')
  // Amber, like every other to-do on this screen. Nothing was refused, so not danger; and
  // the mark stays grey, because colour is earned only by a credential the vendor accepted.
  assert.equal(copy.sentenceState, 'pending')
  assert.equal(S.markTone(copy.sentenceState), 'muted')
  assert.equal(S.needsAttention(copy.sentenceState), false)
})

test('incomplete offers the INSTALL door, named for what it does', () => {
  const acts = G.githubActions('incomplete')
  assert.equal(acts.primary, 'Choose repositories')
  assert.notEqual(acts.primary, 'Connect GitHub',
    'incomplete is back to opening the authorize page, which cannot change this state')
  assert.equal(acts.kebab, true)
})

test('incomplete offers no repository picker, because it has nothing to put in one', () => {
  // `granted` is `grant === 'connected'`, and this grant is not. An empty picker reading
  // "No repositories match" is the same lie the pending state exists not to tell.
  const menu = G.githubMenu('incomplete',
    { canCheck: true, granted: false, account: true, record: 'unset' })
  assert.equal(menu.includes('repos'), false)
  assert.equal(menu.includes('disconnect'), true, 'a grant that exists must be disconnectable')
})

test('a WORKING project credential still outranks an unfinished install', () => {
  // Same rule as pending, same reason: the project's row and the account grant are different
  // records. Somebody whose pasted PAT pushes must not be sent to github.com to fix nothing.
  assert.equal(G.githubRowState(input({ grant: 'incomplete', record: 'valid' })), 'valid')
  assert.equal(G.githubRowState(input({ grant: 'incomplete', record: 'invalid' })), 'invalid')
})

// ── the controls ──────────────────────────────────────────────────────────────────

test('an EXPIRED grant offers Reconnect, not "Connect GitHub"', () => {
  // It used to fall through to the default and get `Connect GitHub`. Beside the row's own
  // sentence — "Needs you to sign in again — the grant expired" — that reads as though
  // nothing is connected, and sends someone to set up an integration they already have.
  //
  // This is the state D3 exists for: `expired` may only ship alongside a REACHABLE way back,
  // because a diagnosis whose fix is on no screen is the R314 defect. The GitHub row composes
  // its own actions, so the remedy `IdentityCard` carries had to be given to it too — that
  // gap shipped for one commit and this is what closes it.
  const acts = G.githubActions('expired')
  assert.equal(acts.primary, 'Reconnect')
  assert.equal(acts.token, true,
    'no paste lane on an expired grant — the account-level grant that ended may not be one '
    + 'this user can renew, and a token is the road that still works')
  assert.equal(acts.kebab, true)
})

test('an unset row still offers Connect GitHub — the fallthrough is narrowed, not removed', () => {
  assert.equal(G.githubActions('unset').primary, 'Connect GitHub')
  assert.equal(G.githubActions('unchecked').primary, 'Connect GitHub')
})

test('a settled identity offers NOTHING inline — the kebab carries every deliberate act', () => {
  const acts = G.githubActions('valid')
  assert.equal(acts.primary, null)
  assert.equal(acts.token, false)
  assert.equal(acts.kebab, true)
})

test('paste is demoted at rest and a PEER in the failure lane', () => {
  // The rule verbatim from components/ProviderConnections/index.tsx:9. At rest one-click is
  // the better path; once it has demonstrably not worked the two are equals, because on some
  // platforms paste is the only path there is.
  assert.equal(G.githubActions('unset').token, false)
  assert.equal(G.githubMenu('unset', { canCheck: false, granted: false }).includes('token'), true)
  assert.equal(G.githubActions('abandoned').token, true,
    'the failure lane hid the paste option behind a kebab — on some platforms that is the '
    + 'only way to connect at all')
})

test('a round trip in flight offers ONE way out and no kebab', () => {
  assert.deepEqual(G.githubActions('connecting'), { primary: 'Cancel', token: false, kebab: false })
  assert.deepEqual(G.githubMenu('connecting', { canCheck: true, granted: true }), [])
})

test('pending offers Check again, and rejected offers Fix', () => {
  assert.equal(G.githubActions('pending').primary, 'Check again')
  assert.equal(G.githubActions('invalid').primary, 'Fix')
  assert.equal(G.githubActions('unset').primary, 'Connect GitHub')
  assert.equal(G.githubActions('abandoned').primary, 'Try again')
})

test('a pasted PAT still gets the one-click upgrade offered', () => {
  for (const state of ['unchecked', 'stored']) {
    assert.equal(G.githubActions(state).primary, 'Connect GitHub')
  }
})

// ── the kebab omits what would do nothing ─────────────────────────────────────────

test('Check now is offered only where the vendor can actually be asked', () => {
  const of = (over) => G.githubMenu(over.state ?? 'valid',
    { canCheck: true, granted: true, account: true, record: 'valid', ...over })
  assert.equal(of({ canCheck: false }).includes('check'), false)
  assert.equal(of({}).includes('check'), true)
  // An empty slot has no record to ask about — `check()` returns early on one, so the item
  // would be offered and then do nothing. THE PROJECT's record decides, not the merged row
  // state: a pending account grant over a project holding nothing is still nothing to ask
  // the vendor about.
  assert.equal(of({ state: 'unset', record: 'unset' }).includes('check'), false)
  assert.equal(of({ state: 'pending', record: 'unset' }).includes('check'), false)
})

test('Change repositories… appears only over a LIVE grant', () => {
  // A pending or unread grant lists nothing, so the item would open a picker whose only
  // possible answer is "No repositories match".
  assert.equal(G.githubMenu('valid', { canCheck: true, granted: true }).includes('repos'), true)
  assert.equal(G.githubMenu('pending', { canCheck: true, granted: false }).includes('repos'), false)
  assert.equal(G.githubMenu('unset', { canCheck: false, granted: false }).includes('repos'), false)
})

test('Disconnect appears only where there is an ACCOUNT to disconnect', () => {
  // It destroys the GitHubAccount and every copy of its token. Offering it over a project
  // holding a hand-pasted PAT and no grant was the previous defect wearing the other shoe: a
  // button that would have deleted nothing at all.
  const opts = { canCheck: true, granted: false, record: 'valid' }
  assert.equal(G.githubMenu('valid', { ...opts, account: false }).includes('disconnect'), false)
  assert.equal(G.githubMenu('valid', { ...opts, account: true }).includes('disconnect'), true)
})

test('Remove from this project appears only where THIS project has a record', () => {
  // The other half. Account-wide disconnect and per-project removal are different acts on
  // different records, and a shared identity makes the difference load-bearing: stopping
  // project A using GitHub must not revoke project B.
  const opts = { canCheck: true, granted: true, account: true }
  assert.equal(G.githubMenu('valid', { ...opts, record: 'valid' }).includes('remove'), true)
  assert.equal(G.githubMenu('pending', { ...opts, record: 'unset' }).includes('remove'), false)
})

test('the kebab is ordered, so the destructive items come last and account-wide is LAST', () => {
  const items = G.githubMenu('valid',
    { canCheck: true, granted: true, account: true, record: 'valid' })
  assert.deepEqual(items, ['check', 'repos', 'install', 'token', 'remove', 'disconnect'])
  assert.equal(items[items.length - 1], 'disconnect')
})

test('a CONNECTED row can add another organization — the gap behind "one org is already connected"', () => {
  // A GitHub App is installed per ACCOUNT, and the listing spans every installation a grant
  // reaches, so adding an org is: install the App on it. The install door existed only on
  // `incomplete` — the one state a working connection is not in — so a fully connected user
  // had nothing to press and no way to reach a second org's repositories at all.
  const live = { canCheck: true, granted: true, account: true, record: 'valid' }
  assert.equal(G.githubMenu('valid', live).includes('install'), true)
  assert.equal(G.githubMenu('unchecked', live).includes('install'), true)
})

test('adding an organization is NOT offered where it could not help', () => {
  // pending is waiting on an org admin, and a second install request does not shorten that
  // wait. `incomplete` already carries the same door as its one inline button, and a kebab
  // item duplicating the button beside it is two controls for one act.
  assert.equal(
    G.githubMenu('pending', { canCheck: true, granted: false, account: true, record: 'unset' })
      .includes('install'),
    false,
  )
  assert.equal(
    G.githubMenu('incomplete', { canCheck: true, granted: false, account: true, record: 'unset' })
      .includes('install'),
    false,
  )
  assert.equal(G.githubActions('incomplete').primary, 'Choose repositories')
  assert.equal(
    G.githubMenu('unset', { canCheck: false, granted: false, account: false, record: 'unset' })
      .includes('install'),
    false,
    'there is no grant to add an organisation TO',
  )
})

// ── the confirm dialog says what will actually happen ─────────────────────────────

test('the disconnect confirm NAMES how many projects lose access', () => {
  // The dialog it replaces claimed to destroy "a secret nobody has a copy of" and then
  // deleted one project's row, leaving every other project pushing under the same identity.
  // The count is SERVED (`GET /github/repos/` → linked_projects) because the browser can see
  // this project's connection and knows nothing about the user's others.
  assert.match(G.disconnectConfirm('octocat', 2), /2 projects/)
  assert.match(G.disconnectConfirm('octocat', 1), /1 project\b/)
  assert.doesNotMatch(G.disconnectConfirm('octocat', 1), /1 projects/)
  assert.match(G.disconnectConfirm('octocat', 0), /No project/)
  for (const n of [0, 1, 2, 7]) {
    assert.doesNotMatch(G.disconnectConfirm('octocat', n), /undefined|NaN/)
    assert.match(G.disconnectConfirm('octocat', n), /^Disconnect @octocat\?/)
  }
})

test('the confirm NAMES THE ACCOUNT, because a user may hold several', () => {
  // D2: connect is per-project, because a user may want to connect a second GitHub
  // account. The old sentence — "deleted for your whole account" —
  // was true of one grant and is a lie the moment there are two: it promises the work
  // identity goes with the personal one. The row above already shows `@login`; the dialog
  // has to agree with it about which identity is on screen.
  assert.match(G.disconnectConfirm('ash-personal', 1), /@ash-personal/)
  assert.doesNotMatch(G.disconnectConfirm('ash-personal', 1), /whole account/i)
  // An unread login degrades rather than rendering `@undefined` or naming nobody's account.
  assert.doesNotMatch(G.disconnectConfirm('', 1), /@|undefined/)
  assert.match(G.disconnectConfirm('', 1), /^Disconnect this GitHub connection\?/)
})

test('the confirm says the grant itself goes, not just this project', () => {
  // Wider than one project is the point: this is the only user-reachable delete for the
  // stored token, and every project holding a copy of THAT grant loses it.
  assert.match(G.disconnectConfirm('octocat', 3), /every project|all your projects/i)
  assert.match(G.disconnectConfirm('octocat', 3), /3 projects lose/)
})

// ── a LOCAL project with no varic.ai session (plan §6 slice 5) ─────────────────────

test('a signed-out local user is told what to do, never offered a button that 409s', () => {
  // Most installs are mostly local projects. Dropping the `!isLocal` gate is what makes
  // the feature real rather than a demo — but a local shell that has never signed
  // in to varic.ai has no account-level grant and never will until it does, so `Connect
  // GitHub` there can only ever return the orchestrator's 409. A control whose sole possible
  // outcome is a refusal is the dead end this whole feature already paid for once.
  const s = G.githubRowState({
    grant: null, record: 'unset', connecting: false, abandoned: false, checking: false,
    signedOut: true,
  })
  assert.equal(s, 'signed_out')
  const acts = G.githubActions(s)
  assert.equal(acts.primary, null, 'no Connect button that cannot succeed')
  assert.equal(acts.token, true, 'paste is the road that works, so it IS the control')
  assert.equal(acts.kebab, false, 'and it is not also duplicated in a kebab')
  assert.deepEqual(
    G.githubMenu(s, { canCheck: true, granted: false, account: false, record: 'unset' }),
    [],
  )
})

test('the signed-out sentence offers the token FIRST and names the sign-in second', () => {
  // A local-only user is a supported user, not a lapsed one: the row must not read as a
  // warning about a missing account. One sentence, both roads, muted colour.
  const copy = G.githubCopy('signed_out', { blurb: 'Pushes branches and opens pull requests.' })
  assert.match(copy.sentence, /token/i)
  assert.match(copy.sentence, /varic\.ai/)
  assert.equal(copy.sentenceState, 'unset', 'nothing has been refused — never a warning tone')
  assert.equal(copy.lane, '', 'one sentence, and there is never a second')
})

test('signing out never buries a credential this project already has', () => {
  // The two facts come from different records, and this is the same ordering rule the pending
  // grant follows: a local project pushing on a pasted PAT keeps reading as working while the
  // same human happens not to be signed in to varic.ai. Telling them to sign in over a token
  // that works is what sends someone off to re-paste a credential that was never the problem.
  const base = { grant: null, connecting: false, abandoned: false, checking: false, signedOut: true }
  assert.equal(G.githubRowState({ ...base, record: 'valid' }), 'valid')
  assert.equal(G.githubRowState({ ...base, record: 'invalid' }), 'invalid')
  assert.equal(G.githubRowState({ ...base, record: 'unchecked' }), 'unchecked')
})

test('an UNRESOLVED session probe is not a signed-out one', () => {
  // `useCloudSession()` is `undefined` until the probe lands, and the row is drawn in that
  // window on every load. Reading undefined as signed-out would flash "sign in to varic.ai"
  // at every signed-in user, every time — so the flag is only ever passed as `=== false`.
  const s = G.githubRowState({
    grant: null, record: 'unset', connecting: false, abandoned: false, checking: false,
    signedOut: undefined,
  })
  assert.equal(s, 'unset')
  assert.equal(G.githubActions(s).primary, 'Connect GitHub')
})

// ── a server with NO GitHub App configured (R445: a web-operator server is usable) ──

test('R445: a 503 from the OAuth start points at the token lane and promotes it to the row', () => {
  // A self-hosted box with no GitHub App answers every `oauth/start/` with a 503. The row used
  // to print the server's "GitHub OAuth is not configured" under a Connect/Fix button that can
  // only 503 again, with the one road that works hidden in the kebab.
  for (const detail of [
    'GitHub OAuth is not configured',
    'GitHub OAuth is not configured: set GITHUB_OAUTH_REDIRECT_URI and GITHUB_OAUTH_SUCCESS_URL',
    'GitHub OAuth is not configured: set GITHUB_APP_SLUG',
  ]) assert.equal(G.oauthUnconfigured(detail), true, detail)
  assert.match(G.OAUTH_UNCONFIGURED, /personal access token/)
  assert.match(G.OAUTH_UNCONFIGURED, /isn’t configured on this server/)
  for (const s of ['unset', 'invalid', 'abandoned', 'expired', 'incomplete', 'unchecked']) {
    const acts = G.githubActions(s, true)
    assert.equal(acts.primary, null, `${s}: no one-click button that can only 503`)
    assert.equal(acts.token, true, `${s}: paste is the row's own control`)
  }
})

test('R445: other start failures, and buttons that never reach OAuth, keep their behaviour', () => {
  assert.equal(G.oauthUnconfigured(''), false)
  assert.equal(G.oauthUnconfigured('GitHub connects through varic.ai — sign in first.'), false)
  assert.equal(G.oauthUnconfigured('Couldn’t start the GitHub connection. Please try again.'), false)
  assert.deepEqual(G.githubActions('unset', false), G.githubActions('unset'))
  assert.equal(G.githubActions('pending', true).primary, 'Check again')
  assert.equal(G.githubActions('connecting', true).primary, 'Cancel')
  assert.equal(G.githubActions('valid', true).primary, null)
  assert.equal(G.githubActions('valid', true).token, false)
})

test('R445: every backend GitHub-OAuth 503 opens with the sentence the row keys on', async () => {
  // oauthUnconfigured matches on WORDS (the hook passes the message, not the status), so a
  // reworded backend 503 would silently stop promoting the token lane. Pin both ends.
  const { readFileSync } = await import('node:fs')
  const src = readFileSync(new URL('../../../services/backend/agentbuilder/api_workflow_github_oauth.py', import.meta.url), 'utf8')
  const msgs = [...src.matchAll(/HttpError\(\s*503,\s*\n?\s*'([^']+)'/g)].map(m => m[1])
  assert.ok(msgs.length >= 3, `expected the three 503 causes, found ${msgs.length}`)
  for (const m of msgs) assert.equal(G.oauthUnconfigured(m), true, m)
})
