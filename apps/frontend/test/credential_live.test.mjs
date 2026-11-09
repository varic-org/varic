// The copy seam for "the credential is saved but this session can't use it".
//
// Pure on purpose. The renderer half (CredentialLiveWarning, SubscriptionSection,
// the Row rail) ships untested — there is no React test runner in this app and the
// rulebook scopes vitest to apps/extension only — so EVERYTHING decidable without a
// DOM lives here and is pinned here: which reason a bridge result maps to, and the
// exact words each reason produces.
//
// Pure-logic tests in the frontend's `node --test test/` convention (see
// bridge_state.test.mjs): esbuild strips the types and node's built-in runner runs it.
//
// Run: npm test -w apps/frontend

import { loadTs } from '../test-support/ts_bundle.mjs'
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'credential-live-test-'))

const load = async (src, name) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(readFileSync(join(here, src), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const {
  notLiveReason, notLiveCopy,
  NOT_LIVE_STATUS, LIVE_STATUS, NOT_CONNECTED_STATUS,
} = await loadTs('../src/components/credentialLive.ts')

// ── notLiveReason: the bridge result → a caveat, or none ─────────────────────
// This is the ONE place `live === false` is tested, and it must never become
// `!live`: an older Electron shell answers a bare { ok:true }, and treating that as
// not-live would warn on every successful connect on every shell built before this
// change.

test('a confirmed push carries no caveat', () => {
  assert.equal(notLiveReason({ ok: true, live: true }), null)
})

test('an OLD SHELL (no live field at all) carries no caveat — behave exactly as today', () => {
  assert.equal(notLiveReason({ ok: true }), null)
  assert.equal(notLiveReason({ ok: true, live: undefined }), null)
})

test('needs_restart and refused each survive as themselves', () => {
  assert.equal(notLiveReason({ ok: true, live: false, reason: 'needs_restart' }), 'needs_restart')
  assert.equal(notLiveReason({ ok: true, live: false, reason: 'refused' }), 'refused')
})

test('live:false with no reason falls back to needs_restart', () => {
  // The recoverable one. Guessing `refused` would tell someone their credential was
  // rejected and route them to a log when a relaunch might well fix it.
  assert.equal(notLiveReason({ ok: true, live: false }), 'needs_restart')
})

test('a failed save carries no caveat — nothing was stored, so "Saved, but…" is false', () => {
  assert.equal(notLiveReason({ ok: false, error: 'OS encryption unavailable' }), null)
  assert.equal(notLiveReason({ ok: false, live: false, reason: 'refused' }), null)
})

// ── The copy. VERBATIM — these strings are the deliverable ───────────────────

test('the one status line every not-live reason shares', () => {
  assert.equal(NOT_LIVE_STATUS, 'Saved — not active in this session')
})

test('the other two status lines', () => {
  assert.equal(LIVE_STATUS, 'Connected')
  assert.equal(NOT_CONNECTED_STATUS, 'Not connected')
})

test('needs_restart tells them to QUIT, and cancels the instruction the 401 gave them', () => {
  const { title, body } = notLiveCopy('needs_restart', 'anthropic')
  assert.equal(title, 'Saved, but this session can’t use it yet')
  assert.equal(body,
    'Quit varic and open it again — credentials are loaded at startup, so saving it '
    + 'again here changes nothing. Anything this project runs on Claude stays signed out until then.')
  // The clause that breaks the loop: the 401's own remedy is "Reconnect", which comes
  // straight back through the code that failed. If this sentence ever loses it, the
  // user circles forever and this whole change buys nothing.
  assert.match(body, /saving it again here changes nothing/)
  // And it must say Quit, not Close: the window closes to the tray, so "close varic"
  // is advice that does nothing.
  assert.match(body, /^Quit varic/)
})

test('refused refuses to promise a relaunch will help, and defends the credential', () => {
  const { title, body } = notLiveCopy('refused', 'anthropic')
  assert.equal(title, 'Saved, but this project’s session didn’t take it')
  assert.equal(body,
    'That’s our bug, not your credential. Saving it again won’t help — send us the '
    + 'app log from Send feedback. Anything this project runs on Claude stays signed out until then.')
  // "That's our bug, not your credential" is load-bearing: the title reads as
  // rejection, and someone who concludes their Claude account is broken goes and
  // re-authorizes it — another loop.
  assert.match(body, /That’s our bug, not your credential/)
  assert.ok(!/Quit varic/.test(body), 'refused must never promise a relaunch cures it')
})

test('the SCOPE is provider-true while the REMEDY stays identical', () => {
  const claude = notLiveCopy('needs_restart', 'anthropic')
  const codex = notLiveCopy('needs_restart', 'openai')
  const google = notLiveCopy('needs_restart', 'google')
  assert.equal(claude.title, codex.title)
  assert.equal(claude.title, google.title)
  assert.ok(codex.body.endsWith('Anything this project runs on OpenAI stays signed out until then.'))
  assert.ok(google.body.endsWith('Anything this project runs on Gemini stays signed out until then.'))
  // One remedy, every provider's scope — composed rather than written out, so the remedy can
  // never drift between providers.
  const remedy = claude.body.slice(0, claude.body.indexOf('Anything this project'))
  assert.ok(codex.body.startsWith(remedy))
  assert.ok(google.body.startsWith(remedy))
})

test('unconfirmed keeps the already-blessed sentence and adds NO scope', () => {
  for (const kind of ['anthropic', 'openai', 'google']) {
    const { title, body } = notLiveCopy('unconfirmed', kind)
    assert.equal(title, 'Connected, but we couldn’t confirm it')
    assert.equal(body, 'Close this and reopen the model list.')
  }
})

test('no string is ever left half-composed', () => {
  for (const reason of ['needs_restart', 'refused', 'unconfirmed']) {
    for (const kind of ['anthropic', 'openai', 'google']) {
      const { title, body } = notLiveCopy(reason, kind)
      assert.ok(title && !title.includes('undefined'), `${reason}/${kind} title: ${title}`)
      assert.ok(body && !body.includes('undefined'), `${reason}/${kind} body: ${body}`)
      assert.ok(body.endsWith('.'), `${reason}/${kind} body must be a sentence: ${body}`)
    }
  }
})

// ── FIX A: `rejected` — the VENDOR refused the credential ────────────────────
//
// The fourth state, and the one the product had no word for. PR #586 proved
// DELIVERY (the orchestrator echoes back the field it was sent) and stopped there;
// its own follow-up list says "the paste lane can still loop: delivery is now proven,
// validity never was." Live on a real machine: `PUT /credentials/ 200`, a 401 eleven
// seconds later, and "✓ Connected" on screen throughout.
//
// WHY IT CANNOT BORROW EITHER NEIGHBOUR'S COPY — this is the whole reason it is a
// state and not a relabel:
//   • needs_restart says "saving it again here changes nothing". For a dead token that
//     is FALSE, and it is the exact sentence that closes the loop R232 opened — it
//     would now be telling the user not to do the one thing that cures it.
//   • refused says "That's our bug, not your credential". Also FALSE: it IS the
//     credential, and this sends them to Send feedback instead of to reconnect.
// Reusing either rebuilds the loop, just with better manners.

test('a vendor REFUSAL survives as itself, never collapsed into a neighbour', () => {
  // Today line 47 returns `refused` only for `refused` and needs_restart for
  // everything else — so a rejection arrives wearing the copy that tells the user
  // not to re-save the credential that a re-save would fix.
  assert.equal(notLiveReason({ ok: true, live: false, reason: 'rejected' }), 'rejected')
})

test('a credential the SESSION HOLDS but the VENDOR REJECTED still warns', () => {
  // THE SHAPE THE PROBE ACTUALLY PRODUCES: { ok, live: true, valid: false, reason }.
  // Both facts are true at once and they are different facts — the running
  // backend did take the token (live), and the token is dead anyway (valid).
  // `notLiveReason` tests `live === false` and would answer null for this, so a
  // verdict that cost a real round-trip to the vendor renders NOTHING.
  assert.equal(
    notLiveReason({ ok: true, live: true, valid: false, reason: 'rejected' }), 'rejected')
})

test('`valid` ABSENT is not `valid:false` — the old-shell rule applies to it too', () => {
  // Same trap as `live`, and it must be read the same way: test `valid === false`,
  // never `!valid`. A shell built before the probe existed answers a bare
  // { ok:true, live:true }, and a truthiness check would warn on every successful
  // connect on every one of them — a new lie replacing the old one.
  assert.equal(notLiveReason({ ok: true, live: true }), null)
  assert.equal(notLiveReason({ ok: true, live: true, valid: undefined }), null)
  assert.equal(notLiveReason({ ok: true, live: true, valid: true }), null)
  // `unknown` is NOT a rejection: the probe timed out or failed for a non-auth
  // reason, and we know nothing. Reporting it as a refusal would send someone to
  // re-authorize an account that was never refused.
  assert.equal(notLiveReason({ ok: true, live: true, reason: 'unknown' }), null)
  assert.equal(
    notLiveReason({ ok: true, live: true, valid: false, reason: 'rejected' }), 'rejected')
})

test('`rejected` copy contradicts neither neighbour, and names the cure', () => {
  const { title, body } = notLiveCopy('rejected', 'anthropic')
  assert.ok(title && !title.includes('undefined'), `no title for rejected: ${title}`)
  assert.ok(body && !body.includes('undefined'), `no body for rejected: ${body}`)
  // The two sentences it may never inherit. Each is true of its own reason and a lie
  // about this one.
  assert.ok(!/saving it again here changes nothing/.test(body),
    'a dead token is cured by saving a live one — this sentence forbids the cure')
  assert.ok(!/our bug, not your credential/.test(body),
    'it IS the credential — this sentence sends them to the app log instead')
  // And it must point at the thing that works. Loose on purpose: the exact wording is
  // the writer's, the DESTINATION is not.
  assert.match(`${title} ${body}`, /reconnect|sign in again|sign-in|expired|no longer valid/i)
})

test('the rejected body still names what is signed out, per provider', () => {
  // `rejected` composes REMEDY + SCOPE like its two neighbours, NOT like `unconfirmed`
  // (which renders the remedy alone because the credential did land). Every provider
  // riding this credential is signed out, and saying so is the point.
  for (const [kind, scope] of [
    ['anthropic', /Claude/], ['openai', /OpenAI/], ['google', /Gemini/],
  ]) {
    const { body } = notLiveCopy('rejected', kind)
    assert.ok(body && !body.includes('undefined'), `${kind}: ${body}`)
    assert.match(body, scope)
    assert.ok(body.endsWith('.'), `${kind} body must be a sentence: ${body}`)
  }
})

test('no reason is aliased onto another’s words', () => {
  // The cheapest wrong fix is `rejected: REMEDY.refused`. It typechecks, it renders,
  // and it reinstates "That's our bug, not your credential" over a dead token.
  const reasons = ['needs_restart', 'refused', 'unconfirmed', 'rejected']
  const copies = reasons.map((r) => notLiveCopy(r, 'anthropic'))
  copies.forEach((c, i) => {
    assert.ok(c.title && !c.title.includes('undefined'), `${reasons[i]} title: ${c.title}`)
    assert.ok(c.body && !c.body.includes('undefined'), `${reasons[i]} body: ${c.body}`)
  })
  assert.equal(new Set(copies.map((c) => JSON.stringify(c))).size, reasons.length,
    'two reasons render identically — one of them is wearing the other’s copy')
})

// ── The allowlists that live ONLY in the type system ─────────────────────────
// Invisible at runtime, so invisible to every test above — and a reason missing from
// either compiles clean and renders nothing. That is exactly how this bug class stays
// silent, so it gets read off the source rather than trusted.

test('the type-level unions carry `rejected` and the probe’s `valid` too', () => {
  const scan = (rel) => readFileSync(join(here, rel), 'utf8')

  // The union moved out of ProviderConnections/providers.ts into src/types/providers.ts
  // when the connection vocabulary became app-global (hooks/ and ProjectsPage/ speak it
  // too). Same scan, one path: the point is still to read the allowlist off the source.
  const union = /export type NotLiveReason\s*=([^\n]*(?:\n\s*\|[^\n]*)*)/
    .exec(scan('../src/types/providers.ts'))
  assert.ok(union, 'NotLiveReason union not found — this scan is stale, fix the test')
  assert.match(union[1], /'rejected'/,
    'the union the whole family is keyed on has no fourth state')

  // Both CredentialPushResult declarations — the ambient one the bridge is typed by
  // and the structural mirror credentialLive owns. They are kept in sync by hand
  // (vite-env.d.ts is ambient and cannot import), which is precisely why they drift.
  for (const rel of ['../src/vite-env.d.ts', '../src/components/credentialLive.ts']) {
    const decl = /interface CredentialPushResult\s*\{[\s\S]*?\n\}/.exec(scan(rel))
    assert.ok(decl, `CredentialPushResult not found in ${rel} — this scan is stale`)
    assert.match(decl[0], /'rejected'/, `${rel}: the reason union has no 'rejected'`)
    assert.match(decl[0], /\bvalid\?\s*:/,
      `${rel}: no optional 'valid' — the probe's verdict cannot cross the bridge`)
  }
})
