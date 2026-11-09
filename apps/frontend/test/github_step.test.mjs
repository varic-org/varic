// What the CREATE WIZARD's GitHub row says, and which repository control each state calls
// for. The two claims that matter are not about words:
//
//   1. `pending` must not read as connected. Shipping the pending state only in Integrations
//      makes the wizard lie (plan §8 R-2): the user reaches Create believing they have a
//      credential GitHub never minted.
//   2. `pending` HIDES the repository field rather than disabling it. An empty picker reads as
//      "you granted no repositories" — the one sentence this state exists not to say — and a
//      disabled empty picker is the same lie with the cursor turned off.
//
// A REACT-FREE LEAF with type-only imports, so esbuild strips the types and node runs the
// real function.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'github-step-test-'))

async function load(rel, name) {
  const file = join(outDir, name)
  writeFileSync(file, transformSync(readFileSync(join(here, rel), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const W = await load('../src/pages/ProjectsPage/ProjectModal/githubStatus.ts', 'githubStatus.mjs')
const status = (grant, phase = 'idle', input) => W.githubStepStatus(grant, phase, input)

// ── pending: not connected, and the field is GONE ─────────────────────────────────

test('a PENDING grant is never drawn as connected', () => {
  const s = status('pending')
  assert.notEqual(s.color, 'success.solid',
    'the wizard paints a pending org request in the colour of a live connection')
  assert.equal(s.color, 'warning.solid')
  assert.equal(s.text, 'Waiting for approval')
})

test('pending HIDES the repository field — an empty picker would claim the grant is empty', () => {
  assert.equal(status('pending').repoField, 'hidden')
  assert.notEqual(status('pending').repoField, 'picker')
})

test('the hidden field is replaced by copy that says what unblocks Create', () => {
  // A cloud project needs a repository (the server 422s without one), so this lane must not
  // promise "create now, pick later" — that was the e2e #2 bug one sentence over.
  const s = status('pending', 'idle', { org: 'acme-corp' })
  assert.equal(s.text, 'Waiting for approval from acme-corp')
  assert.equal(s.lane,
    'An admin has to approve Varic for acme-corp. Once they do, pick the repository here: '
    + 'a cloud project needs one.')
  assert.doesNotMatch(s.lane, /create the project now/)
})

test('the org degrades out instead of printing undefined', () => {
  // What ships today: GitHub's `setup_action=request` redirect names no account, so there is
  // nothing stored to serve.
  const s = status('pending')
  assert.doesNotMatch(s.text, /undefined/)
  assert.doesNotMatch(s.lane, /undefined/)
  assert.match(s.lane, /^An admin has to approve Varic\. /)
})

// ── connected: the picker, and only then ──────────────────────────────────────────

test('only a LIVE grant turns the repository field into a picker', () => {
  assert.equal(status('connected').repoField, 'picker')
  for (const grant of [null, 'unset', 'revoked', 'incomplete', 'pending']) {
    assert.notEqual(status(grant).repoField, 'picker',
      `${grant} offers a picker that can only be empty`)
  }
})

test('a connected account names itself when we know the login, and reads Connected when we do not', () => {
  assert.equal(status('connected', 'idle', { login: 'octocat' }).text, 'Connected — @octocat')
  assert.equal(status('connected').text, 'Connected')
  assert.equal(status('connected').color, 'success.solid')
  // Nothing left for a Connect button to do.
  assert.equal(status('connected').canConnect, false)
})

test('an INCOMPLETE grant does NOT get to say "Connected" and stop there', () => {
  // The defect this replaces: `incomplete` rendered the same word `connected` does, in the
  // same colour, beside a free-text repo field — so a user typed a repo, pressed Create, and
  // `link-repo` 409'd (`_granted` answers `incomplete`, not `connected`) on a project the
  // screen had just called Connected. The identity IS real (pushes work), and the install is
  // NOT finished. One sentence has to carry both.
  const s = status('incomplete')
  assert.notEqual(s.text, 'Connected',
    'incomplete is claiming a finished connection again — the repo it accepts cannot be linked')
  assert.match(s.text, /Connected/, 'the working half of the truth went missing')
  assert.match(s.text, /can’t see any repositories/)
  assert.notEqual(s.color, 'success.solid',
    'an unfinished install is wearing the colour of a live one')
  assert.equal(s.color, 'warning.solid')
  // A token that pushes has earned the brand mark; the picker still cannot be offered.
  assert.equal(s.live, true)
  assert.equal(s.repoField, 'text')
  assert.equal(s.canConnect, true, 'there is no way left to complete the install')
  assert.match(s.lane, /Choose which repositories/, 'nothing says how to finish it')
})

test('incomplete opens the INSTALL page, and its button stops saying Connect', () => {
  // The two are different github.com endpoints. Authorize always completes and grants no
  // repositories — so an already-authorized identity pressing Connect gets a successful
  // round trip back to this exact state, forever. The lane used to instruct exactly that
  // (*"press Connect GitHub to finish it"*), which is an instruction that cannot work.
  const s = status('incomplete')
  assert.equal(s.connectAction, 'install')
  assert.equal(s.connectLabel, 'Choose repositories')
  assert.doesNotMatch(s.lane, /Connect GitHub/,
    'the copy is telling the user to press the button that cannot change this state')
})

test('a first connect takes the connect action, whatever url the server puts behind it', () => {
  // RENAMED TWICE, and the second rename is the reason for this name. This read "opens the
  // AUTHORIZE page, never the install page", which was true of `installations/new` — that
  // dead-ends for anyone who already has the App, rendering `Configure` with no code and no
  // callback. The server's answer was NOT to switch to authorize but to move to
  // `select_target`, which always renders the account chooser AND authorizes on the way
  // through, because authorize alone shows an already-authorized user no screen and so could
  // never reach a second org.
  //
  // So `connectAction: 'connect'` no longer means "the authorize endpoint". It means `url`,
  // and `url` is select_target. The assertions below were always about WHICH ACTION a first
  // connect takes, and that is unchanged; only the sentence describing it was stale.
  //
  // Third turn, 2026-09-21 — `url` became authorize; the action did not move, again. The
  // title is now the thing that is stable across all three: which ACTION a first connect
  // takes. Which page sits behind that action is the server's business and is pinned there
  // (`agentbuilder/tests/test_github_oauth.py`), not here.
  for (const grant of [null, 'unset', 'revoked']) {
    assert.equal(status(grant).connectAction, 'connect', `${grant} opens the wrong page`)
    assert.equal(status(grant).connectLabel, 'Connect GitHub')
  }
})

test('an ABANDONED retry opens AUTHORIZE — the one door that answers when nothing is left to install', () => {
  // THE CLAIM THIS FILE ALREADY MADE, on a vehicle that died under it. This used to assert
  // `'connect'` and sit inside the test above, back when `connect` meant the authorize
  // endpoint. Once `url` became select_target, that same line started pinning the opposite of
  // what it was written to protect: retrying an abandoned trip through the door that had just
  // produced no code. For the commonest cause of `abandoned` — an App already installed —
  // that is a loop with no exit, and a user hit it (2026-09-21).
  assert.equal(status('unset', 'abandoned').connectAction, 'authorize')
})

test('pending asks AGAIN through the install page, because that is what an admin approves', () => {
  // Authorize would mint the user another token and ask no admin anything.
  const s = status('pending')
  assert.equal(s.connectAction, 'install')
  assert.equal(s.connectLabel, 'Ask again')
})

test('no state offers a button with no label', () => {
  for (const grant of [null, 'unset', 'connected', 'pending', 'revoked', 'incomplete']) {
    for (const phase of ['idle', 'connecting', 'abandoned']) {
      const s = status(grant, phase)
      if (s.canConnect) {
        assert.ok(s.connectLabel.length > 0, `${grant}/${phase} renders an unlabelled button`)
      }
    }
  }
})

test('the vendor mark earns its brand colour ONLY where GitHub said the identity works', () => {
  // Not "a grant row exists", which is the bug that once painted a rejected Slack in cheerful
  // Slack purple — and not "the picker is shown" either, since `incomplete` pushes fine.
  const live = [null, 'unset', 'connected', 'pending', 'revoked', 'incomplete']
    .filter(g => status(g).live)
  assert.deepEqual(live.sort(), ['connected', 'incomplete'])
  assert.equal(status('connected', 'connecting').live, false,
    'a round trip in flight is wearing the colour of the grant it has not landed yet')
})

// ── the round trip outranks the stored grant ──────────────────────────────────────

test('while a browser is open the row says so and offers no second Connect', () => {
  const s = status('unset', 'connecting')
  assert.equal(s.text, 'Waiting for GitHub in your browser…')
  assert.equal(s.canConnect, false)
  assert.match(s.lane, /this page updates on its own/)
  // The account clause is the honest half of D2: GitHub has no `prompt=select_account`, so a
  // second account is reachable only by switching account on github.com. Say so; never fake
  // a picker.
  assert.match(s.lane, /signed in to there/)
  // Even over a grant that was connected before the user pressed anything.
  assert.equal(status('connected', 'connecting').text, 'Waiting for GitHub in your browser…')
})

test('an abandoned round trip is muted and offers Connect again', () => {
  const s = status('unset', 'abandoned')
  assert.equal(s.text, 'Didn’t finish — the browser never came back.')
  assert.equal(s.color, 'fg.muted')
  assert.equal(s.canConnect, true)
  assert.equal(s.repoField, 'text')
})

// ── nothing connected: today's field, not an empty picker ─────────────────────────

test('unset, revoked and an unreadable grant all say Not connected and keep the text field', () => {
  // Three states, one piece of advice, so they share one row rather than inventing three.
  // `text` and not `picker` is the paste-is-a-peer rule applied to the field: you can still
  // type a repo and paste a token.
  for (const grant of [null, 'unset', 'revoked']) {
    const s = status(grant)
    assert.equal(s.text, 'Not connected')
    assert.equal(s.color, 'fg.muted')
    assert.equal(s.canConnect, true)
    assert.equal(s.repoField, 'text')
    assert.equal(s.lane, '')
  }
})

test('no state this row can reach hides the repository field except pending', () => {
  // The field disappearing is a big claim; exactly one state is allowed to make it.
  const hidden = [null, 'unset', 'connected', 'revoked', 'incomplete', 'pending']
    .filter(g => status(g).repoField === 'hidden')
  assert.deepEqual(hidden, ['pending'])
})

// ── edit mode: the SAME field, and never the wizard's third state ──────────────────
//
// Edit must allow changing the repo. Edit mode had its own free-text Repository box that
// none of this feature ever reached, so a repository could only be typed — including by
// someone who had just picked it from the grant one screen earlier.

test('a connected grant makes edit mode’s Repository field the picker', () => {
  assert.equal(W.editRepoField(status('connected')), 'picker')
})

test('edit mode NEVER hides the field — not being connected must not make a project uneditable', () => {
  // `pending` is the state that hides it in the wizard, where a Connect row above is already
  // saying why. The edit panel has no such row: a vanished field there is a repository that
  // cannot be changed, with nothing on screen explaining it — the reported bug, in a new state.
  for (const grant of [null, 'unset', 'revoked', 'incomplete', 'pending']) {
    assert.equal(W.editRepoField(status(grant)), 'text',
      `edit mode drew something other than the text box for a ${grant} grant`)
  }
  assert.equal(W.editRepoField(status('pending')), 'text')
  assert.equal(W.editRepoField(status('unset', 'connecting')), 'text')
})

// ── a server with no GitHub App: the token lane IS the way forward ─────────────────
//
// Self-host e2e: the wizard's primary "Connect GitHub" 503s on a box with no GitHub App, and a
// second press is the same 503. Like the Integrations row (`githubActions(state, oauthOff)`),
// the one-click button goes and the paste lane is promoted to be the row's control.

test('oauthOff drops every one-click button and promotes the token lane', () => {
  for (const [grant, phase] of [[null, 'idle'], ['unset', 'idle'], ['revoked', 'idle'],
    ['incomplete', 'idle'], ['pending', 'idle'], ['unset', 'abandoned']]) {
    const s = status(grant, phase, { oauthOff: true })
    assert.equal(s.canConnect, false, `${grant}/${phase} still offers a button that can only 503`)
    assert.equal(s.pasteOnly, true, `${grant}/${phase} hides the only road that works`)
  }
})

test('without oauthOff nothing changes — the button is offered and paste stays a peer', () => {
  const s = status('unset')
  assert.equal(s.canConnect, true)
  assert.notEqual(s.pasteOnly, true)
})

test('oauthOff does not touch a connected grant — there is no button to drop', () => {
  assert.deepEqual(status('connected', 'idle', { oauthOff: true }), status('connected'))
})
