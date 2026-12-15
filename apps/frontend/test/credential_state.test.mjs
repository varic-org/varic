// The two answers on the Integrations screen that are invisible when they are wrong.
//
// `credentialState.ts` decides three things no screenshot can check:
//
//   1. HOW EACH STATE IS DRAWN AND WORDED. `unchecked` painted as danger accuses a token
//      nobody has asked about — the exact confusion ("I created a classic token and it is
//      giving me invalid error") that started this whole phase; `stored` painted amber is a
//      task the user can never finish. WHICH state a row is in is no longer decided here:
//      it is served (`Connection.state`), classified by `credentials_core.state`, because
//      this file and cloud's `_validation_state` were one rule written twice and they
//      disagreed about an unstamped row — the gate spent it, this screen warned about it.
//   2. WHAT THE SCREEN DOES WITH A ROW IT WAS SERVED — whether it promotes it onto tinted
//      ground, whether the mark earns its colour, which sentence a save gets. Those are
//      renderings of the served state and they stay here.
//   3. HOW MANY SOLID BUTTONS ARE ON THE SCREEN. Exactly one, or — when nothing needs
//      attention — none at all. A second filled control is the screen quietly going back
//      to what it was, and nothing fails when it happens.
//
// The module is a REACT-FREE LEAF with one type-only import, so esbuild strips the types
// and node's built-in runner executes the real code (the pattern credential_live.test.mjs
// established). This is not a source assertion.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
import { loadDir } from '../test-support/ts_dir.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const read = (rel) => readFileSync(join(here, rel), 'utf8')
const { transformSync } = createRequire(import.meta.url)('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'credential-state-test-'))

async function load(rel, name) {
  const file = join(outDir, name)
  writeFileSync(file, transformSync(read(rel), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

// THE DIRECTORY, not one file. `credentialState.ts` became `credentialState/` (the verdict
// in `verdict.ts`, the record in `index.ts`); reading the barrel is what keeps the next split
// invisible here instead of silently testing whatever is left behind.
const CRED_DIR = join(here, '../src/pages/DevToolsPage/IntegrationsTab/credentialState')
const S = await loadDir(CRED_DIR)

const NOW = Date.parse('2026-09-07T12:00:00Z')
// `state` is SERVED. It defaults to the commonest one here and every test that means
// something else says so, because that is how a row arrives: classified by
// `credentials_core.state` on the plane that holds it. WHICH stamps produce WHICH state is
// pinned in `services/credentials_core/tests/test_state.py` and is deliberately not re-asserted
// here — this file used to answer it independently, and its answer disagreed with the run
// gate about the most common row in the product.
const row = (id, cfg = {}, extra = {}) => ({
  id, integration: 'github', name: `row-${id}`, public_config: cfg, secret_keys: ['token'],
  state: 'unchecked', can_check: true, ...extra,
})

// ── the state vocabulary ─────────────────────────────────────────────────────────

test('a connection nobody has asked about is NOT CHECKED, never rejected', () => {
  // The whole reason the third state exists. Nothing refused this token; nobody asked.
  assert.equal(S.recordState(row(1)), 'unchecked')
  assert.equal(S.statusLabel('unchecked'), 'Not checked yet')
  assert.equal(S.SENTENCE_COLOR.unchecked, 'warning.solid')
  assert.notEqual(S.SENTENCE_COLOR.unchecked, S.SENTENCE_COLOR.invalid,
    'unchecked shares a colour with invalid — a token nobody asked about is being '
    + 'reported as one the vendor refused')
})

test('the state is READ off the row, never worked out from its stamps again', () => {
  // The 2026-09-08 deletion. This function classified the three stamp keys itself and
  // cloud's `_validation_state` classified the same three separately — one rule, two
  // implementations, disagreeing about an unstamped row: the gate spent that credential
  // while this screen told the user it was unverified. Whatever the plane served is what
  // the screen says, including for stamps this file would once have read the other way.
  const refused = row(1, { validated_at: '2026-09-07T11:00:00Z' }, { state: 'invalid' })
  assert.equal(S.recordState(refused), 'invalid',
    'the screen re-derived a state and overrode the one the plane served')
})

test('a row from a backend too old to classify it is UNCHECKED, not a second opinion', () => {
  // "We were not told" is honestly not-checked. Deriving one here is the thing being
  // deleted, so the fallback is a constant and never a re-reading of the stamps.
  const { state, ...old } = row(1, { validated_at: '2026-09-07T11:00:00Z' })
  assert.equal(state, 'unchecked')
  assert.equal(S.recordState(old), 'unchecked')
})

test('a REJECTED row carries the vendor’s own words', () => {
  const r = row(1, { validation_error: 'Bad credentials', validated_at: '2026-09-07T11:00:00Z' },
    { state: 'invalid' })
  assert.equal(S.recordState(r), 'invalid')
  assert.equal(
    S.statusLabel('invalid', { ...S.stampsOf(r), now: NOW }),
    'Rejected — Bad credentials · checked 1h ago',
  )
})

test('a WORKING row says when it was checked', () => {
  const r = row(1, { validated_at: '2026-09-07T11:00:00Z', validation_error: '' },
    { state: 'valid' })
  assert.equal(S.recordState(r), 'valid')
  assert.equal(S.statusLabel('valid', { ...S.stampsOf(r), now: NOW }), 'Working — checked 1h ago')
})

test('a credential NOTHING CAN ASK ABOUT says so, instead of waiting forever', () => {
  // ~20 of the 23 catalog integrations have no vendor check on either plane, and neither has
  // the local Claude subscription. They used to read "Not checked yet" — a promise of a
  // check that was never coming — in amber, permanently, beside a `Check now` that 400s.
  const db = row(1, {}, { integration: 'database', state: 'stored', can_check: false })
  assert.equal(S.recordState(db), 'stored')
  assert.equal(S.statusLabel('stored'), 'Saved — no check for this one')
  assert.equal(S.SENTENCE_COLOR.stored, 'fg.muted',
    'a state the user can never clear is painted as a warning — a task nobody can finish')
  assert.equal(S.needsAttention('stored'), false)
  assert.equal(S.savedNote('stored'), 'There is no check for this one.')
  assert.equal(S.savedNote('unchecked'), 'It has not been checked yet.')
})

test('no record and no legacy secret is NOT CONNECTED', () => {
  assert.equal(S.recordState(null, null), 'unset')
  assert.equal(S.recordState(null, { set: false, valid: false, validatedAt: null }), 'unset')
  assert.equal(S.statusLabel('unset'), 'Not connected')
})

test('a legacy secret nobody validated is unchecked, not rejected', () => {
  // `last_validation_error` is ONE field shared by two secrets, so "not valid" alone
  // cannot be attributed to either of them. Only a stamp proves somebody asked.
  assert.equal(S.recordState(null, { set: true, valid: false, validatedAt: null }), 'unchecked')
  assert.equal(S.recordState(null, { set: true, valid: false, validatedAt: '2026-09-07T11:00:00Z' }), 'invalid')
  assert.equal(S.recordState(null, { set: true, valid: true, validatedAt: '2026-09-07T11:00:00Z' }), 'valid')
})

test('a connection outranks the legacy row it was adopted from', () => {
  // Otherwise a cleared Settings credential keeps describing the record that acts.
  const r = row(1, { validated_at: '2026-09-07T11:00:00Z' }, { state: 'valid' })
  assert.equal(S.recordState(r, { set: true, valid: false, validatedAt: '2026-01-01T00:00:00Z' }), 'valid')
})

test('every state renders words, so colour is never the only signal', () => {
  for (const state of ['unset', 'unchecked', 'stored', 'valid', 'invalid', 'checking']) {
    const label = S.statusLabel(state, { error: 'nope', validatedAt: '2026-09-07T11:00:00Z', now: NOW })
    assert.ok(label && label.length > 2, `${state} renders no label`)
  }
})

// ── which row acts: SERVED, and the lesson that survived the deletion ────────────

// The function this section used to test is gone. `ConnectionRow.acts` is computed by
// `credentials_core.preference_key` itself on both planes and the UI reads it.
//
// KEEPING THE LESSON, because it is the whole reason the field exists. The deleted mirror
// ranked rows by their position in the response as its creation-order tiebreak, and
// cloud's `list_connections` serves `Connection.Meta.ordering` = `['integration','name']`.
// So between two connections a user made by hand, preference was ALPHABETICAL: renaming
// `Work` to `Zed` silently changed which credential this screen said was spending their
// money. That is the identical bug `credresolve/store.py` was fixed for earlier in the
// same change, re-derived from scratch in a second language days later.
//
// Half of this is executed (the module really exports no such function) and half is a
// source assertion on the consumer, which is the strongest this app has — it mounts no
// components. A component runner arriving later should replace the source half.

test('the ordering rules are NOT re-derived on this side', () => {
  for (const name of ['actingRow', 'preferenceKey', 'preference_key']) {
    assert.equal(S[name], undefined,
      `credentialState exports ${name} — the precedence is being decided in two languages `
      + 'again, and the TypeScript copy is free to drift on its own schedule')
  }
})

test('the acting row is the one the SERVER flagged, not the first or the best-named', () => {
  const INDEX = read('../src/pages/DevToolsPage/IntegrationsTab/index.tsx')
  const rowOf = INDEX.slice(INDEX.indexOf('const rowOf'), INDEX.indexOf('const rowOf') + 400)
  assert.match(rowOf, /c\.acts/,
    'the acting row is chosen without reading `acts` — the server computes it precisely '
    + 'so this screen does not have to, and every other basis has already been wrong once')
  assert.ok(!/\.sort\(|\[0\]|localeCompare|\.name\s*[<>]/.test(rowOf),
    'the selection sorts, indexes or compares names: cloud lists by `Meta.ordering` '
    + '(alphabetical), so a rename would change which credential this screen calls acting')
})

// ── the conflict record ───────────────────────────────────────────────────────────

test('a conflict is the pair, addressed by the row that carries the record', () => {
  const winner = row(7)
  const loser = row(9, { conflict: true, conflict_winner_id: 7, adopted_from: 'project_credential' })
  const pair = S.findConflict([winner, loser])
  assert.equal(pair.winner.id, 7)
  assert.equal(pair.loser.id, 9, 'the resolve call is addressed to the LOSER — it is the '
    + 'only row of the pair that names its partner')
})

test('a conflict whose winner was deleted by hand is no longer a conflict', () => {
  const loser = row(9, { conflict: true, conflict_winner_id: 7 })
  assert.equal(S.findConflict([loser]), null,
    'a choice is offered between a row and a row that no longer exists')
})

test('two ordinary connections are not a conflict', () => {
  assert.equal(S.findConflict([row(1), row(2)]), null)
})

// ── exactly one solid button ──────────────────────────────────────────────────────

const slot = (id, state, formOpen = false) => ({ id, state, formOpen })

test('NOTHING needs attention ⇒ no solid button at all', () => {
  assert.equal(S.soleSolidButton([slot('github', 'valid'), slot('anthropic', 'valid')], false), null)
})

test('an unresolved conflict outranks everything', () => {
  const out = S.soleSolidButton([slot('github', 'unset'), slot('anthropic', 'unset', true)], true)
  assert.deepEqual(out, { kind: 'keep' })
})

test('the first REJECTED identity owns the fill', () => {
  assert.deepEqual(
    S.soleSolidButton([slot('github', 'valid'), slot('anthropic', 'invalid')], false),
    { kind: 'connect', slot: 'anthropic' },
  )
})

test('an EMPTY slot never earns the fill — nothing is wrong with a new project', () => {
  // `unset` used to rank beside `invalid`, so a project created ten seconds ago opened
  // with a filled button shouting at it about the most predictable fact about itself. The
  // fill is for something that is WRONG, or for the commit you are in the middle of making.
  assert.equal(S.soleSolidButton([slot('github', 'unset'), slot('anthropic', 'unset')], false), null)
  assert.deepEqual(
    S.soleSolidButton([slot('github', 'unset'), slot('anthropic', 'invalid')], false),
    { kind: 'connect', slot: 'anthropic' },
    'an empty slot outranked a REJECTED one — the fill is on the thing that is fine',
  )
})

test('an open form owns the fill only when no identity is broken', () => {
  assert.deepEqual(
    S.soleSolidButton([slot('github', 'valid', true), slot('anthropic', 'valid')], false),
    { kind: 'save', slot: 'github' },
  )
})

test('a slot with its form open does not ALSO claim a Connect', () => {
  // Both would be filled otherwise: the card renders the form in place of the button, so
  // a Connect that still won the arbitration would put the fill on a control nobody can
  // see and leave Save outlined.
  const out = S.soleSolidButton([slot('github', 'unset', true)], false)
  assert.deepEqual(out, { kind: 'save', slot: 'github' })
})

test('`unchecked` alone never earns the fill', () => {
  // Nothing is broken — nobody has asked yet — and a filled button here would make every
  // freshly migrated project look like it had a problem.
  assert.equal(S.soleSolidButton([slot('github', 'unchecked'), slot('anthropic', 'valid')], false), null)
})

// ── quiet lines vs promoted cards ─────────────────────────────────────────────────

test('ONLY a rejection is promoted onto tinted ground', () => {
  // The screen has exactly one alarm. It used to be spent on `unset` too, which painted a
  // brand-new project's whole identity section amber for the crime of being brand new.
  assert.equal(S.needsAttention('invalid'), true)
  assert.equal(S.needsAttention('valid'), false)
  assert.equal(S.needsAttention('checking'), false, 'a row in flight must not make the '
    + 'layout jump under the pointer that pressed Check now')
  assert.equal(S.needsAttention('unset'), false,
    'an empty slot is tinted — a project that was never set up is being drawn as broken')
  assert.equal(S.needsAttention('unchecked'), false,
    'a secret nobody has asked about is tinted, which is the accusation this file exists to stop')
})

test('adjacent quiet slots share one container and source order is preserved', () => {
  const runs = S.quietRuns([slot('github', 'valid'), slot('anthropic', 'valid')])
  assert.equal(runs.length, 1)
  assert.equal(runs[0].quiet, true)
  assert.deepEqual(runs[0].items.map(s => s.id), ['github', 'anthropic'])
})

test('a promoted slot splits the container instead of reordering the list', () => {
  const runs = S.quietRuns([slot('github', 'invalid'), slot('anthropic', 'valid')])
  assert.deepEqual(runs.map(r => [r.quiet, r.items.map(s => s.id)]),
    [[false, ['github']], [true, ['anthropic']]],
    'a list that rearranges itself when you fix something is worse than two containers')
})

test('an open form promotes a healthy slot too', () => {
  const runs = S.quietRuns([slot('github', 'valid', true)])
  assert.equal(runs[0].quiet, false)
})

test('a turned-off row is quiet whatever the vendor last said about it', () => {
  // Nothing is spending it, so a rejection on it is an alarm about something that cannot
  // happen — and the screen has exactly one alarm to spend. A slot carries no `enabled`
  // and keeps promoting.
  const runs = S.quietRuns([{ ...slot('slack', 'invalid'), enabled: false }, slot('github', 'invalid')])
  assert.deepEqual(runs.map(r => [r.quiet, r.items.map(s => s.id)]), [[true, ['slack']], [false, ['github']]])
})

// ── what this screen can actually do to a slot ───────────────────────────────────

test('LOCAL Claude offers neither Check now nor Remove, and explains nothing', () => {
  // `POST /validate/` 400s for it — the check is driving the CLI, which has three verdicts,
  // and `unknown` cannot go into a two-state stamp without recording a rejection the vendor
  // never made. `clear: ['anthropic']` blanks the metered key, a different credential, and
  // the seam refills the subscription at the next boot. Both buttons would lie.
  const p = S.slotPolicy('anthropic', true)
  assert.equal(p.canRemove, false, 'a Remove that revokes nothing is offered')
  // `canCheck` is NOT here any more, and its absence is the fix. The same question was
  // answered here for the two identity slots and NOWHERE for the ~20 catalog connections,
  // which is how `Check now` came to be offered on rows where it could only 400. It is
  // `Connection.can_check` now — served by the plane that would have to do the asking.
  // AND NO SENTENCE. The policy used to carry "Sealed in this Mac's keychain — sign out in
  // Claude to revoke it.", rendered under the row; it was cut on sight.
  // A row states what a credential is FOR and offers one action; it does not teach the
  // storage model. The reason survives as the docstring on `slotPolicy`, where the next
  // reader needs it and the user never did.
  assert.deepEqual(Object.keys(p).sort(), ['canRemove'],
    'the policy grew a field the row would render — a second sentence is the thing that was cut')
})

test('GitHub is a plain per-project record on BOTH planes', () => {
  // It used to be the machine's one sign-in on desktop, so a Remove here revoked it for
  // every project on the Mac and the confirm carried a blast-radius sentence. The token is
  // the project's own connection row now — there is nothing left to warn about.
  for (const isLocal of [true, false]) {
    const p = S.slotPolicy('github', isLocal)
    assert.equal(p.canRemove, true)
    assert.ok(!('reason' in p), 'a caveat is carried for a blast radius that no longer exists')
  }
})

test('CLOUD offers everything with no caveat — both are per-project columns', () => {
  for (const slot of ['github', 'anthropic']) {
    const p = S.slotPolicy(slot, false)
    assert.equal(p.canRemove, true, `${slot} is refused on cloud, where clear really nulls it`)
    assert.ok(!('reason' in p))
  }
})

// ── colour unless it failed ───────────────────────────────────────────────────────

test('a vendor mark is grey ONLY when the vendor refused the credential or it ran out', () => {
  // A rejected Slack in cheerful Slack purple is the screen being pleased about a failure.
  // Anything short of a failure keeps the vendor's own colour, as Browse shows it.
  for (const state of ['invalid', 'expired']) {
    assert.equal(S.markTone(state), 'muted', `${state} still wears its brand colour`)
  }
  for (const state of ['valid', 'unset', 'unchecked', 'stored', 'checking', 'pending']) {
    assert.equal(S.markTone(state), 'brand', `${state} went grey without anything failing`)
  }
})

test('markTone covers every state SENTENCE_COLOR covers', () => {
  // The two live side by side so they cannot drift. A state added to one and missed by the
  // other renders `undefined` as a colour, which Chakra quietly drops.
  for (const state of Object.keys(S.SENTENCE_COLOR)) {
    assert.ok(['muted', 'default', 'brand'].includes(S.markTone(state)), `${state} has no mark tone`)
  }
})

test('the status body speaks for GitHub and Claude only — every other slot is a plain row', () => {
  // `PUT /credentials/ {clear}` 422s any other name on both planes, and the status body
  // carries stamps for exactly these two, so a third slot reading it would borrow Claude's.
  const status = {
    github_set: true, github_valid: true, github_validated_at: '2026-09-07T00:00:00Z',
    anthropic_set: true, anthropic_valid: false, anthropic_validated_at: null,
    last_validation_error: '',
  }
  assert.deepEqual([...S.CLEARABLE].sort(), ['anthropic', 'github'])
  assert.equal(S.legacyFor('github', status, false).set, true)
  assert.equal(S.legacyFor('anthropic', status, false).set, true)
  for (const key of ['slack', 'openai', 'gemini']) {
    assert.equal(S.legacyFor(key, status, false), null, `${key} read Claude's stamps`)
  }
})

test('a key the project itself holds is a saved slot, not an empty one', () => {
  // The create dialog and the model picker file an OpenAI or Gemini key on the project
  // (`provider_keys_set`), where every run reads it. No connection row exists for it, and
  // the slot used to say "Not connected / Add key" about a key in use.
  const status = { provider_keys_set: ['google', 'openai'], key_tails: { google: 'AIza…abcd', openai: 'sk-…abcd' } }
  for (const key of ['openai', 'gemini']) {
    const held = S.legacyFor(key, status, false)
    assert.equal(S.recordState(null, held), 'stored', key)
    assert.equal(S.statusLabel(S.recordState(null, held)), 'Saved — no check for this one')
  }
  // Gemini is filed under its vendor's name, and one vendor's key is not the other's.
  assert.equal(S.recordState(null, S.legacyFor('gemini', { key_tails: { openai: 'sk-…abcd' } }, false)), 'unset')
  assert.equal(S.recordState(null, S.legacyFor('openai', { key_tails: {} }, false)), 'unset')
  // R635: a workspace key acting for the project is not the project's own slot.
  assert.equal(S.recordState(null, S.legacyFor('openai', { provider_keys_set: ['openai'] }, false)), 'unset')
  assert.equal(S.recordState(null, S.legacyFor('openai', {}, false)), 'unset')
  // A row, where there is one, is still the record the slot draws.
  assert.equal(S.recordState({ state: 'valid' }, S.legacyFor('openai', status, false)), 'valid')
})

test('a check that could not reach the vendor is not a rejection', () => {
  // `credentials_core.validate._unreachable` stamps a transport failure like a refusal. The
  // vendor said nothing about the token, so the row is drawn not-asked: amber, its own
  // sentence, `Check now` — never the red card with `Fix`.
  const row = { state: 'invalid', public_config: { validation_error: 'Could not reach GitHub (ConnectError).', validated_at: null } }
  const state = S.recordState(row)
  assert.equal(state, 'unchecked')
  assert.equal(S.needsAttention(state), false)
  const v = S.rowVerdict({ state, error: row.public_config.validation_error })
  assert.equal(v.sentence, 'Could not check — Could not reach GitHub. The token is saved.')
  assert.equal(v.color, 'warning.solid')
  assert.equal(v.remedy.label, 'Check now')
  // The backend's own word for it, where it is served, needs no sentence to agree.
  assert.equal(S.recordState({ state: 'invalid', unreached: true, public_config: { validation_error: 'x' } }), 'unchecked')
  assert.equal(S.recordState({ state: 'valid', unreached: true, public_config: {} }), 'valid')
  // A real refusal keeps every word and its colour, whatever it mentions.
  for (const error of ['GitHub rejected the token (HTTP 403).', "GitHub token is missing the required 'repo' scope.", 'It said: Could not reach GitHub (X).', '']) {
    const refused = { state: 'invalid', public_config: { validation_error: error } }
    assert.equal(S.recordState(refused), 'invalid', error)
  }
  // An honest not-asked row says what it always said.
  assert.equal(S.statusLabel('unchecked'), 'Not checked yet')
  // The status body's GitHub answer, where there is no row, reads the same way.
  const legacy = { set: true, valid: false, validatedAt: '2026-09-07T11:00:00Z', error: 'Could not reach GitHub (ReadTimeout).' }
  assert.equal(S.recordState(null, legacy), 'unchecked')
})

test('a row no card claims says the one thing to do, and offers no remedy', () => {
  // A vendor that was cut, or a database engine with no driver: nothing can spend it.
  const v = S.rowVerdict({ state: 'invalid', enabled: true, unsupported: true, error: 'refused', now: NOW })
  assert.equal(v.sentence, 'Not supported — remove it')
  assert.equal(v.color, 'warning.solid', 'nothing was refused — amber, not red')
  assert.equal(v.remedy, null)
  assert.equal(v.dimmed, false)
  assert.equal(S.markToneOfMany, undefined, 'the browse card colour survived the grid')
})

// ── `unchecked` is not terminal (the 2026-09-08 live bug) ────────────────────────

test('a signed-in LOCAL subscription reads Working, not "Not checked yet" forever', () => {
  // THE BUG, at the surface that showed it: a signed-in Claude row still read
  // "Not checked yet".
  //
  // Nothing on this side was wrong — `recordState` reads the stamp correctly and always did.
  // The row simply never carried one: sign-in stored the token and stamped nothing, boot
  // adoption created the pointer and stamped nothing, and `POST /validate/` refuses this
  // credential with 400 by design. `unchecked` had no exit.
  //
  // The exit is now `POST /credentials/revalidate/`, which the sign-in path already calls
  // (`sealAndPushToken` -> `credential-validity.js`) and which now writes what it learns. This
  // pins the WIRE SHAPE that route produces against the sentence the user reads, so a
  // stamp written under a key this file does not check fails HERE rather than on screen.
  const signedIn = row(9, { adopted_from: 'os_keychain', validated_at: '2026-09-07T12:00:00Z',
    validation_error: '' }, { integration: 'anthropic', acts: true, state: 'valid', can_check: false })
  assert.equal(S.recordState(signedIn), 'valid')
  assert.equal(S.statusLabel('valid', { ...S.stampsOf(signedIn), now: NOW }), 'Working — checked just now')
  // ...and it stays quiet. A settled credential earns no alarm and no solid button.
  assert.equal(S.needsAttention('valid'), false)
  assert.equal(S.markTone('valid'), 'brand', 'the vendor said yes and the mark did not earn its colour')
})

test('the unstamped row that caused it is still never a rejection', () => {
  // The fix may not be bought by making silence read as success. An adopted row nobody has
  // asked about yet — the state every project sat in — is still not an accusation, and still
  // earns no alarm. Only a real verdict moves it.
  //
  // It is `stored` and no longer `unchecked`, which is the cloud half of the same lesson: a
  // LOCAL Claude row is the subscription, `validate` has no check for it on this plane, and
  // "Not checked yet" was therefore a wait for something that could never arrive. The
  // sentence now says what is true until the sign-in path stamps a real verdict on it.
  const adopted = row(9, { adopted_from: 'os_keychain' },
    { integration: 'anthropic', acts: true, state: 'stored', can_check: false })
  assert.equal(S.recordState(adopted), 'stored')
  assert.equal(S.needsAttention('stored'), false)
})

test('a probe that could not confirm anything leaves the row exactly as it was', () => {
  // `unknown` writes NOTHING server-side, which means this screen must never be handed a
  // row stamped `validated_at: null` by a probe nobody could complete — that reads as a
  // rejection. Pinned here as the shape that must not arrive: if it ever does, the sentence
  // accuses a vendor that refused nothing.
  const wronglyStamped = row(9, { validated_at: null, validation_error: 'could not check' },
    { integration: 'anthropic', acts: true, state: 'invalid', can_check: false })
  assert.equal(S.recordState(wronglyStamped), 'invalid',
    'this is what an `unknown` stamp would look like on screen — the server must never write it')
})

// ── the wire vocabulary and this screen's, checked against each other ────────────

test('a row served WITHOUT `enabled` is ON — an older backend degrades nothing', () => {
  // The trap this closes: `c.enabled && …` is falsy on `undefined`, so a wire that predates the
  // column would silently stop promoting REJECTED rows onto their tinted ground and would hide
  // `Check now` on every row. One feature quietly disabling two others by omission.
  assert.equal(S.isEnabled({ id: 1 }), true, 'a row that says nothing reads as turned off')
  assert.equal(S.isEnabled({ id: 1, enabled: true }), true)
  assert.equal(S.isEnabled({ id: 1, enabled: false }), false)
  assert.equal(S.isEnabled(null), true, 'a slot with no row at all cannot be turned off')
})

test('an expired grant says the grant expired, and offers the fix on the row', () => {
  // The R314 defect said the other way round: a diagnosis whose fix exists on no screen. So
  // the sentence and the remedy come from ONE call — they were computed apart, and a row
  // could say "the grant expired" beside a button offering to check it again, which would
  // run, fail the same way, and change nothing.
  const v = S.rowVerdict({ state: 'expired', enabled: true, now: NOW })
  assert.match(v.sentence, /sign in again/, 'an expired grant does not say what to do')
  assert.equal(v.remedy.label, 'Reconnect')
  assert.notEqual(v.remedy.variant, 'solid',
    'an inline remedy is solid — `soleSolidButton` guarantees ONE filled control per screen, '
    + 'and N rows each carrying one breaks that invariant N times over')
})

test('a turned-off row says so instead of its verdict, and offers Turn on', () => {
  // `enabled` is a second axis, so a disabled row still HAS a verdict — but "Rejected" on a
  // connection nothing is spending is an alarm about a thing that cannot happen, and the
  // row's one sentence slot goes to the fact that actually governs it.
  const v = S.rowVerdict({ state: 'invalid', enabled: false, error: 'the vendor refused it', now: NOW })
  assert.match(v.sentence, /Turned off/)
  assert.match(v.sentence, /settings kept/, 'it does not say the settings survive, which is '
    + 'the whole difference between turning off and removing')
  assert.equal(v.remedy.label, 'Turn on')
  assert.equal(v.dimmed, true)
})

test('no state carries a SOLID inline remedy — the one fill belongs to the screen', () => {
  for (const state of ['valid', 'invalid', 'unchecked', 'stored', 'expired', 'checking']) {
    for (const enabled of [true, false]) {
      const r = S.rowVerdict({ state, enabled, now: NOW }).remedy
      if (r) assert.ok(['outline', 'ghost'].includes(r.variant), `${state}/${enabled}: ${r.variant}`)
    }
  }
})

test('a row with a check in flight does not offer the button that started it', () => {
  assert.equal(S.rowVerdict({ state: 'checking', enabled: true, now: NOW }).remedy, null)
})

test('a healthy row offers no inline remedy at all', () => {
  for (const state of ['valid', 'stored']) {
    assert.equal(S.rowVerdict({ state, enabled: true, now: NOW }).remedy, null,
      `${state} promotes a button — the kebab is for the actions a healthy row still offers`)
  }
})

test('every state the backend can serve has a sentence, a colour and a mark tone', () => {
  // THE ONE SEAM A SERVED FIELD OPENS. The classification moved to
  // `credentials_core/state.py` so the run gate and this screen could stop disagreeing —
  // and the price is that a state added there arrives here as a string nothing has a case
  // for. `statusLabel` would fall off its switch and return undefined, `SENTENCE_COLOR`
  // would hand Chakra a missing token, and the row would render a blank line. Nothing goes
  // red; the sentence simply vanishes.
  //
  // So the Python file is read and its states are extracted. Not a source assertion about
  // behaviour — the behaviour is asserted above — but a spelling check across a language
  // boundary that no compiler spans.
  // EVERY module-level string constant, not a hand-written alternation. The list used to name
  // its four states, which meant a FIFTH state added on the Python side was invisible to the
  // one test written to catch exactly that — the repo's most expensive rule (a stale pattern
  // matches nothing and the assertion passes over an empty haystack) living inside the guard.
  // `expired` was added on 2026-09-09 and this test stayed green until the count was bumped by
  // hand, which is one bump away from never being bumped at all.
  const py = readFileSync(join(here, '../../../services/credentials_core/state.py'), 'utf8')
  const wire = [...py.matchAll(/^[A-Z][A-Z_]* = '([a-z_]+)'$/gm)].map(m => m[1])
  assert.ok(wire.length >= 5,
    `extracted only ${wire.length} states — the extraction rotted and now proves nothing`)
  for (const state of wire) {
    assert.ok(S.SENTENCE_COLOR[state], `${state} is served by the backend and has no colour`)
    assert.ok(S.statusLabel(state), `${state} is served by the backend and renders no sentence`)
    assert.ok(['muted', 'default', 'brand'].includes(S.markTone(state)), `${state}: no mark tone`)
  }
  // And the other way: the three states this screen adds are the ONLY ones it adds. Each is
  // something no ROW can be — `unset` is the absence of one, `checking` is a render flag over
  // an in-flight request, and `pending` lives on the user's account-level `GitHubAccount`,
  // which has no row on any project. Anything else in this map is a state the backend cannot
  // serve, invented here.
  const extra = Object.keys(S.SENTENCE_COLOR).filter(k => !wire.includes(k))
  assert.deepEqual(extra.sort(), ['checking', 'pending', 'unset'],
    'this screen invented a state the backend cannot serve, or lost one it can')
})

// ── which DOOR can ask the vendor again (the tail of the 2026-09-08 bug) ─────────

test('a signed-in LOCAL subscription can always be re-asked, from the project door', () => {
  // WHAT #648 LEFT. The stamp is written now, but only by the sign-in path, and that path
  // probes only on a CONFIRMED push (`sealAndPushToken`: `push.live === true`). When the
  // probe never lands — an older shell that reports no `live`, a verdict of `unknown`, a
  // timeout — the row keeps no stamp, and NOTHING ON THE SCREEN CAN ASK AGAIN:
  // `check()` returns early without a row, `Check now` is gated on `row.can_check` which is
  // false for this credential, and `POST /connections/{id}/validate/` refuses it with a 400
  // whose own advice — "use Revalidate on this project" — names a control no screen has.
  //
  // So that sentence is reachable again by a different route, and this time it is
  // terminal at the SURFACE rather than in the store. The exit is the door the 400 already
  // points at: `POST /credentials/revalidate/`, the R234 probe that actually asks Anthropic
  // and stamps what it hears. This picks the door; it never invents the verdict.
  const adopted = row(9, { adopted_from: 'os_keychain' },
    { integration: 'anthropic', acts: true, state: 'stored', can_check: false })
  assert.equal(S.checkPath(adopted, { key: 'anthropic', isLocal: true, credentialSet: true }), 'project')
  // ...and with no row at all, which is what a project that signed in after boot looks like
  // until adoption next runs. This is the case `check()` used to drop on the floor.
  assert.equal(S.checkPath(null, { key: 'anthropic', isLocal: true, credentialSet: true }), 'project')
  // A rejection is re-askable too — the user fixes the account and needs to say "try again".
  const rejected = row(9, { validation_error: 'Anthropic refused it' },
    { integration: 'anthropic', acts: true, state: 'invalid', can_check: false })
  assert.equal(S.checkPath(rejected, { key: 'anthropic', isLocal: true, credentialSet: true }), 'project')
})

test('the project door opens for nothing else — it is one credential, not a fallback', () => {
  // The revalidate route probes the project's Claude SUBSCRIPTION and only that. Offering it
  // anywhere else would run a Claude check and report the answer against another vendor's
  // name, which is the "green tick for the wrong credential" defect one layer up.
  assert.equal(S.checkPath(null, { key: 'github', isLocal: true, credentialSet: true }), 'none')
  // Cloud has a real per-connection check for Anthropic (the metered API key IS checkable),
  // so it goes through the ordinary door and must not be special-cased here.
  const cloudKey = row(9, {}, { integration: 'anthropic', acts: true, state: 'unchecked' })
  assert.equal(S.checkPath(cloudKey, { key: 'anthropic', isLocal: false, credentialSet: true }), 'connection')
  // Nothing stored = nothing to ask about. "Check" on an empty slot asks the vendor about
  // a credential that does not exist and spends a real model call to be told so.
  assert.equal(S.checkPath(null, { key: 'anthropic', isLocal: true, credentialSet: false }), 'none')
})

test('a checkable row always goes through its own door, never the project one', () => {
  // `can_check` is SERVED (`credentials_core.validate.checkable`) and stays the authority.
  // This function routes; it does not re-decide what can be checked.
  const github = row(1, {}, { can_check: true })
  assert.equal(S.checkPath(github, { key: 'github', isLocal: true, credentialSet: true }), 'connection')
})
