// CONNECT WITH SIGN-IN — what a signed-in row says, when a wait is over, and the run log's
// one line per source a step could not ask.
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
const out = mkdtempSync(join(tmpdir(), 'sign-in-'))
async function load(rel, name) {
  const file = join(out, `${name}.mjs`)
  writeFileSync(file, transformSync(readFileSync(join(here, rel), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}
const S = await load('../src/pages/DevToolsPage/IntegrationsTab/signIn.ts', 'signIn')
const R = await load('../src/pages/DevToolsPage/WorkflowsTab/sourceReasons.ts', 'sourceReasons')

const NOW = Date.parse('2026-12-11T12:00:00Z')
const st = (over) => ({ state: 'needs_sign_in', reason: '', connected_by_name: '', connected_by_you: false,
  connected_at: null, error_code: '', ...over })
const say = (status, timedOut = false) =>
  S.signInVerdict(S.shownOf(status, timedOut), status, 'Sentry', 'Sentry', NOW)

test('Connect is offered for a preset that signs in, and only then', () => {
  assert.equal(S.offersSignIn({ auth_modes: ['oauth', 'token'] }), true)
  assert.equal(S.offersSignIn({ auth_modes: ['token'] }), false)
  assert.equal(S.offersSignIn({}), false)
  assert.equal(S.isSignInRow({ public_config: { auth: 'oauth' } }), true)
  assert.equal(S.isSignInRow({ public_config: { url: 'x' } }), false)
})

test('connected says who and when — "You" for the person reading it, the year only when not this one', () => {
  const at = '2026-12-03T10:00:00Z'
  assert.equal(say(st({ state: 'connected', connected_by_you: true, connected_by_name: 'Asha', connected_at: at })).sentence,
    'Connected by You · 3 Dec')
  const v = say(st({ state: 'connected', connected_by_name: 'Priya', connected_at: '2025-03-03T10:00:00Z' }))
  assert.equal(v.sentence, 'Connected by Priya · 3 Mar 2025')
  assert.equal(v.color, 'success.solid')
  assert.equal(v.tone, 'brand')
  assert.equal(v.action, null)
})

test('reconnect needed names whose sign-in stopped, or that they left', () => {
  const expired = say(st({ state: 'expired', reason: 'expired', connected_by_name: 'Priya' }))
  assert.equal(expired.sentence, 'Reconnect needed: Priya’s sign-in stopped working')
  assert.equal(expired.color, 'warning.solid')
  assert.equal(expired.action.label, 'Reconnect')
  assert.equal(expired.action.ariaLabel, 'Reconnect Sentry (opens your browser)')
  assert.equal(say(st({ state: 'expired', reason: 'left', connected_by_name: 'Priya' })).sentence,
    'Reconnect needed: Priya is no longer on this project')
})

test('not signed in offers Connect, with a muted mark', () => {
  const v = say(st())
  assert.equal(v.sentence, 'Not signed in. Steps skip it until someone connects.')
  assert.equal(v.action.kind, 'connect')
  assert.equal(v.tone, 'muted')
})

test('every outcome of a wait has its own sentence and remedy', () => {
  assert.equal(say(st({ state: 'waiting' })).sentence, 'Finish signing in to Sentry in your browser…')
  assert.equal(say(st({ state: 'waiting' })).action.ariaLabel, 'Cancel Sentry sign-in')
  assert.equal(say(st({ state: 'error', error_code: 'access_denied' })).sentence, 'Sign-in cancelled in Sentry.')
  assert.equal(say(st({ state: 'waiting' }), true).sentence, 'Didn’t finish. The browser never came back.')
  const refused = say(st({ state: 'error', error_code: 'refused_address' }))
  assert.equal(refused.sentence, 'Sentry won’t sign in to this server’s address. Use a token instead.')
  assert.equal(refused.action.kind, 'token')
  const failed = say(st({ state: 'error', error_code: 'other' }))
  assert.equal(failed.sentence, 'Couldn’t finish signing in to Sentry. Try again.')
  assert.equal(failed.color, 'danger.solid')
  assert.equal(failed.action.label, 'Try again')
})

test('a wait that ran out never hides a sign-in that landed', () => {
  assert.equal(S.shownOf(st({ state: 'connected' }), true), 'connected')
  assert.equal(S.shownOf(null), 'loading')
})

test('the poll toasts once, on the way out of waiting', () => {
  assert.equal(S.settledToast('waiting', 'connected', 'Sentry'), 'Sentry connected.')
  assert.equal(S.settledToast('waiting', 'cancelled', 'Sentry'), 'Sign-in cancelled in Sentry.')
  assert.equal(S.settledToast('waiting', 'waiting', 'Sentry'), '')
  assert.equal(S.settledToast('connected', 'connected', 'Sentry'), '')
  assert.equal(S.settledToast('loading', 'connected', 'Sentry'), '')
  assert.equal(S.settledToast('waiting', 'not_signed_in', 'Sentry'), '', 'Cancel: the row says it, no toast twice')
  assert.equal(S.settledToast('waiting', 'failed', 'Sentry'), 'Couldn’t finish signing in to Sentry. Try again.')
})

test('the vendor is the catalog preset\'s name, never "Sentry 2"; a typed one is its host', () => {
  const presets = [{ id: 'github-mcp', name: 'GitHub' }, { id: 'sentry', name: 'Sentry' }]
  const row = (preset, url) => ({ name: 'Sentry 2', public_config: { preset, url } })
  assert.equal(S.vendorOf(row('github-mcp', 'https://api.githubcopilot.com/mcp/'), presets), 'GitHub', 'the name, not the id capitalised')
  assert.equal(S.vendorOf(row('sentry', 'https://mcp.sentry.dev/mcp'), presets), 'Sentry')
  assert.equal(S.vendorOf(row('sentry', 'https://mcp.sentry.dev/mcp'), null), 'mcp.sentry.dev', 'before the catalog answers')
  assert.equal(S.vendorOf({ name: 'acme logs', public_config: { url: 'https://logs.acme.com/mcp' } }, presets), 'logs.acme.com')
})

test('a signed-in row whose address moved says to connect again, not to re-enter secrets', () => {
  const v = say(st({ reason: 'moved' }))
  assert.equal(v.sentence, 'The address changed. Connect again to sign in.')
  assert.equal(v.action.kind, 'connect')
})

test('the landing tab says what happened and that it can be closed', () => {
  const v = () => 'Sentry'
  assert.equal(S.signInReturn('?tab=integrations&signin=connected&conn=4', v), 'Sentry connected. You can close this tab.')
  assert.equal(S.signInReturn('?signin=error&conn=4&code=access_denied', v), 'Sign-in cancelled in Sentry. You can close this tab.')
  assert.equal(S.signInReturn('?tab=integrations', v), null)
  assert.match(S.returnPageSentence('?signin=connected'), /^Signed in\./)
})

test('the run log: one line per source not asked, "Integrations" linking to the row', () => {
  const lines = R.notReachedLines([
    { name: 'Sentry', reason: 'nobody has signed in — connect it in Integrations', id: '7' },
    { name: 'Sentry', reason: 'Priya’s sign-in expired — reconnect it in Integrations', id: 7 },
    { name: 'Sentry', reason: 'couldn’t reach Sentry to renew the sign-in', id: '7' },
    { name: 'acme logs', reason: 'it needs a sign-in — connect it in Integrations' },
    'junk',
  ])
  const text = (l) => l.before + l.link + l.after
  assert.deepEqual(lines.map(text), [
    'Sentry wasn’t asked: nobody has signed in. Connect it in Integrations.',
    'Sentry wasn’t asked: Priya’s sign-in expired. Reconnect it in Integrations.',
    'Sentry wasn’t asked: couldn’t reach Sentry to renew the sign-in.',
    'acme logs wasn’t asked: it needs a sign-in. Connect it in Integrations.',
  ])
  assert.equal(lines[0].href, '/devtools?tab=integrations&conn=7')
  assert.equal(lines[1].href, '/devtools?tab=integrations&conn=7')
  assert.equal(lines[2].href, null)
  assert.equal(lines[3].href, '/devtools?tab=integrations')
  assert.deepEqual(R.notReachedLines(undefined), [])
})

test('the run log: a grant whose connector left names them and links the row', () => {
  const [line] = R.notReachedLines([
    { name: 'Sentry', reason: 'Priya is no longer on this project — reconnect it in Integrations', id: '7' },
  ])
  assert.equal(line.before + line.link + line.after,
    'Sentry wasn’t asked: Priya is no longer on this project. Reconnect it in Integrations.')
  assert.equal(line.href, '/devtools?tab=integrations&conn=7')
})
