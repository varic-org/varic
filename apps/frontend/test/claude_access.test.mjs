// How a project pays for Claude: the answers on that screen that render perfectly when wrong.
//
// `components/ClaudeAccess/claudeAccess.ts` decides, without a DOM:
//   1. WHETHER THE CONTROL EXISTS AT ALL. The orchestrator has no such choice and must keep
//      the screens it shipped with — for its own projects (no `model_access`) and for the
//      cloud projects whose status it proxies from a backend that does send one.
//   2. WHAT EACH OPTION'S STATE IS, read off the served record, and what it says. A token
//      beside a key is only ever "saved": the stamps on that record describe the key.
//   3. THAT ONLY THE OPTION BEING SPENT IS COLOURED. A rejected key nothing uses is not news.
//   5. WHETHER A TICKET'S DOLLAR FIGURE IS MONEY. On a subscription it is not.
//
// A react-free leaf with type-only imports: esbuild strips the types and node runs the real
// module. This is not a source assertion.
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
const out = join(mkdtempSync(join(tmpdir(), 'claude-access-test-')), 'claudeAccess.mjs')
writeFileSync(out, transformSync(
  readFileSync(join(here, '../src/components/ClaudeAccess/claudeAccess.ts'), 'utf8'),
  { loader: 'ts', format: 'esm' },
).code)
const A = await import(out)

const status = (over = {}) => ({
  anthropic_set: false, anthropic_valid: false, subscription_set: false, model_access: 'subscription', ...over,
})

test('no model_access means no choice: the screen keeps its old shape', () => {
  assert.equal(A.accessInUse({}), null)
  assert.equal(A.accessInUse(null), null)
  assert.equal(A.claudeSlot(status({ model_access: undefined }), null), null)
  assert.equal(A.costBasis(undefined), 'spend')
})

test('where the field is served, it is the choice', () => {
  assert.equal(A.accessInUse({ model_access: 'subscription' }), 'subscription')
  assert.equal(A.accessInUse({ model_access: 'api_key' }), 'api_key')
})

test('an API key reads the served state, and silence is "not checked yet"', () => {
  assert.equal(A.optionState('api_key', status(), null), 'unset')
  const set = status({ anthropic_set: true })
  assert.equal(A.optionState('api_key', set, { state: 'valid' }), 'valid')
  assert.equal(A.optionState('api_key', set, { state: 'invalid' }), 'invalid')
  assert.equal(A.optionState('api_key', set, { state: 'unchecked' }), 'unchecked')
  assert.equal(A.optionState('api_key', set, null), 'unchecked')
})

test('a subscription token is judged by a run, and only when no key shares its record', () => {
  assert.equal(A.optionState('subscription', status(), { state: 'valid' }), 'unset')
  const set = status({ subscription_set: true })
  assert.equal(A.optionState('subscription', set, { state: 'stored' }), 'saved')
  assert.equal(A.optionState('subscription', set, { state: 'unchecked' }), 'saved')
  assert.equal(A.optionState('subscription', set, { state: 'valid' }), 'working')
  assert.equal(A.optionState('subscription', set, { state: 'invalid' }), 'refused')
  // The stamps describe the key now: a rejected KEY must not read as a refused TOKEN.
  const both = status({ subscription_set: true, anthropic_set: true })
  assert.equal(A.optionState('subscription', both, { state: 'invalid' }), 'saved')
  assert.equal(A.optionState('subscription', both, { state: 'valid' }), 'saved')
})

test('where the server keeps the token’s own answer, a key beside it changes nothing', () => {
  const worked = status({ subscription_set: true, anthropic_set: true, subscription_validated_at: '2026-10-06T10:00:00Z', subscription_error: '' })
  // Switched to a key and back: the record's stamps are the key's, the token still worked.
  assert.equal(A.optionState('subscription', worked, { state: 'invalid' }), 'working')
  assert.equal(A.checkedAt('subscription', worked, '2026-01-01T00:00:00Z'), '2026-10-06T10:00:00Z')
  assert.equal(A.checkedAt('api_key', worked, '2026-01-01T00:00:00Z'), '2026-01-01T00:00:00Z')
  const refused = status({ subscription_set: true, subscription_validated_at: null, subscription_error: 'Claude did not accept…' })
  assert.equal(A.optionState('subscription', refused, { state: 'valid' }), 'refused')
  const unrun = status({ subscription_set: true, anthropic_set: true, subscription_validated_at: null, subscription_error: '' })
  assert.equal(A.optionState('subscription', unrun, { state: 'valid' }), 'saved')
})

test('a state says what it is, and a key nobody reached is not "Rejected"', () => {
  assert.equal(A.stateWords('invalid', { asked: true, error: 'Anthropic rejected the API key' }),
    'Rejected — Anthropic rejected the API key')
})

test('only the option being spent is ever coloured', () => {
  assert.equal(A.stateColor('working', true), 'success.solid')
  assert.equal(A.stateColor('valid', true), 'success.solid')
  assert.equal(A.stateColor('refused', true), 'danger.solid')
  assert.equal(A.stateColor('invalid', true), 'danger.solid')
  assert.equal(A.stateColor('unchecked', true), 'warning.solid')
  assert.equal(A.stateColor('unset', true), 'fg.muted')
  for (const s of ['working', 'valid', 'refused', 'invalid', 'unchecked', 'saved', 'unset']) {
    assert.equal(A.stateColor(s, false), 'fg.muted', `${s}, not in use`)
  }
})

test('the Integrations row names the choice, then its state, and has three buttons', () => {
  assert.equal(A.rowSentence('subscription', 'working', { ago: '2m ago' }), 'Claude subscription · Working — checked 2m ago')
  assert.equal(A.rowSentence('api_key', 'valid', { ago: 'just now' }), 'API key · Working — checked just now')
  assert.equal(A.rowSentence('subscription', 'unset'), 'Claude subscription · Not connected')
  assert.equal(A.rowButton('unset'), 'Connect Claude')
  assert.equal(A.rowButton('refused'), 'Fix')
  assert.equal(A.rowButton('invalid'), 'Fix')
  for (const s of ['saved', 'working', 'valid', 'unchecked']) assert.equal(A.rowButton(s), 'Manage')
})

test('the row is tinted only when the option being spent is refused', () => {
  // `invalid` is the one list state that earns tinted ground and the solid button.
  assert.equal(A.rowState('refused'), 'invalid')
  assert.equal(A.rowState('invalid'), 'invalid')
  assert.equal(A.rowState('unset'), 'unset')
  assert.equal(A.rowState('saved'), 'stored')
  assert.equal(A.rowState('unchecked'), 'unchecked')
  // Both saved, subscription in use, key rejected: the row follows the subscription.
  const both = status({ subscription_set: true, anthropic_set: true })
  assert.equal(A.claudeSlot(both, { state: 'invalid', can_check: true }).state, 'saved')
})

test('Check now is offered only for a key that is in use and saved', () => {
  const key = status({ model_access: 'api_key', anthropic_set: true })
  assert.equal(A.claudeSlot(key, { state: 'valid', can_check: true }).door, 'connection')
  assert.equal(A.claudeSlot(key, { state: 'valid', can_check: false }).door, 'project')
  assert.equal(A.claudeSlot(status({ model_access: 'api_key' }), null).door, 'none')
  const sub = status({ subscription_set: true, anthropic_set: true })
  assert.equal(A.claudeSlot(sub, { state: 'valid', can_check: true }).door, 'none')
})

test('the chip follows the choice', () => {
  const sub = status({ subscription_set: true })
  assert.deepEqual(A.chipView('subscription', sub, null), { ok: true, title: 'Claude subscription connected' })
  assert.equal(A.chipView('subscription', sub, { state: 'invalid' }).ok, false)
  assert.equal(A.chipView('subscription', status(), null).title, 'Claude needs attention')
  // A local project switched to a key no longer reads its stored token as health.
  assert.equal(A.chipView('api_key', status({ subscription_set: true, model_access: 'api_key' }), null).ok, false)
  assert.deepEqual(A.chipView('api_key', status({ anthropic_set: true, anthropic_valid: true }), null),
    { ok: true, title: 'Claude API key working' })
})

test('a subscription the server rules out carries the server\'s sentence', () => {
  assert.equal(A.subscriptionUnavailable({ subscription_available: true }), null)
  // A backend older than the capability says nothing up front.
  assert.equal(A.subscriptionUnavailable({}), null)
  assert.equal(A.subscriptionUnavailable(null), null)
  assert.equal(A.subscriptionUnavailable({ subscription_available: false, subscription_unavailable_reason: 'Not here.' }), 'Not here.')
  assert.equal(A.subscriptionUnavailable({ subscription_available: false }), 'This project can’t use a Claude subscription.')
})

test('removing what is in use says tickets stop; removing the other does not', () => {
  assert.match(A.removeConfirm('api_key', true), /tickets will not run/)
  assert.match(A.removeConfirm('subscription', true), /tickets will not run/)
  assert.doesNotMatch(A.removeConfirm('api_key', false), /tickets/)
  assert.doesNotMatch(A.removeConfirm('subscription', false), /tickets/)
})

test('a ticket on a subscription shows plan usage, never a charge', () => {
  assert.equal(A.costBasis('subscription'), 'plan')
  assert.equal(A.costBasis('api_key'), 'spend')
  assert.equal(A.costLabel('spend', 0.0412), '$0.0412')
  assert.equal(A.costLabel('plan', 0.0412), '≈ $0.0412 plan usage')
  // `$0.0000` on a subscription reads as free forever, or as broken.
  assert.equal(A.costLabel('plan', 0), 'plan usage')
  assert.equal(A.costLabel('spend', 0), '$0.0000')
})

test('no internal name reaches the screen', () => {
  // The VALUES: what is drawn. The keys are the code's own names for the two options.
  const said = (v) => (typeof v === 'string' ? [v] : typeof v === 'function' ? [v('subscription'), v('api_key')]
    : Object.values(v).flatMap(said))
  const words = said(A.COPY).join('\n')
  for (const banned of ['model_access', 'oauth', 'OAuth', 'auth mode', 'api_key', 'setup token', 'metered']) {
    assert.ok(!words.includes(banned), `${banned} is in the copy`)
  }
})

// ── a subscription the server rules out is not an option at all ──────────────────────

const REASON = 'A cloud project on this server can only use an API key: it does not store Claude subscription tokens.'
const read = (rel) => readFileSync(join(here, rel), 'utf8')

test('the workspace holds: its key is the API-key option, its token the subscription', () => {
  assert.deepEqual(A.workspaceAccesses(null), [])
  assert.deepEqual(A.workspaceAccesses({ keys: [{ provider: 'openai' }] }), [])
  assert.deepEqual(A.workspaceAccesses({ keys: [{ provider: 'anthropic' }] }), ['api_key'])
  assert.deepEqual(
    A.workspaceAccesses({ keys: [{ provider: 'subscription' }, { provider: 'anthropic' }] }),
    ['subscription', 'api_key'],
  )
})

test('a create picks what the workspace already holds, the subscription first on this computer', () => {
  assert.equal(A.createDefault(false, []), 'subscription')
  assert.equal(A.createDefault(false, ['api_key']), 'api_key')
  assert.equal(A.createDefault(false, ['subscription', 'api_key']), 'subscription')
  assert.equal(A.createDefault(true, ['subscription']), 'api_key')
})
