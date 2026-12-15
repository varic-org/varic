// The naming pane's decision layer (NamingSection renders what this module decides):
// where the auto-appended id fragment is, where a chip lands, which input a refusal
// belongs under, and which variables are legal in which field. Pure on purpose, testable
// without a DOM, per the rulebook's "no vitest outside apps/extension" line.
//
// Pure-logic tests in the frontend's `node --test test/` convention (see
// bridge_state.test.mjs): esbuild strips the types and node's built-in runner executes.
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
const out = mkdtempSync(join(tmpdir(), 'naming-state-test-'))

const load = async (src, name) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(readFileSync(join(here, src), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const {
  splitAppendedId, insertToken, saveRefusal, fieldError, variablesFor, emptyableTokens, withIssue,
  namingCaption, namingDirty, suggestionOf, ASKS_FOR_A_KEY,
} =
  await load('../src/pages/DevToolsPage/SettingsTab/namingState.ts', 'namingState.mjs')

const branchPreview = (over = {}) => ({
  valid: true,
  rendered: 'ENG/ge-014-checkout-redesign-s58',
  id_auto_appended: true,
  id_start: 29,
  falls_back_to_default: false,
  detail: null,
  ...over,
})

// ── splitAppendedId: the accent fragment is the server's offset, never a search ──

test('the appended id is sliced at the offset the server gave', () => {
  assert.deepEqual(splitAppendedId(branchPreview()), {
    head: 'ENG/ge-014-checkout-redesign-',
    appended: 's58',
  })
})

test('a template that placed {id} itself gets no fragment', () => {
  assert.deepEqual(
    splitAppendedId(branchPreview({
      rendered: 'ENG/s58-checkout-redesign',
      id_auto_appended: false,
      id_start: null,
    })),
    { head: 'ENG/s58-checkout-redesign', appended: '' },
  )
})

// The id token can legitimately appear in the user's own fixed text. Painting the
// FIRST match instead of the server's offset would underline the wrong three characters
// — which is worse than underlining none, because it claims varic added text it did not.
test('the fragment is not the first occurrence of the id token in the name', () => {
  const { head, appended } = splitAppendedId(branchPreview({
    rendered: 's58/checkout-redesign-s58',
    id_start: 22,
  }))
  assert.equal(head, 's58/checkout-redesign-')
  assert.equal(appended, 's58')
})

test('an offset past the end of the name paints nothing', () => {
  assert.deepEqual(splitAppendedId(branchPreview({ rendered: 'short', id_start: 99 })),
    { head: 'short', appended: '' })
})

test('a null offset on an appended name paints nothing', () => {
  assert.deepEqual(splitAppendedId(branchPreview({ id_start: null })),
    { head: 'ENG/ge-014-checkout-redesign-s58', appended: '' })
})

test('a name that is nothing but the appended id is painted whole', () => {
  assert.deepEqual(splitAppendedId(branchPreview({ rendered: 's58', id_start: 0 })),
    { head: '', appended: 's58' })
})

// ── insertToken: the caret is the whole point of a chip ──────────────────────────

test('a token lands at the caret and the caret follows it', () => {
  assert.deepEqual(insertToken('ENG/-s58', 4, 4, '{slug}'),
    { value: 'ENG/{slug}-s58', caret: 10 })
})

test('a selection is replaced, not pushed aside', () => {
  assert.deepEqual(insertToken('ENG/{ticket}', 4, 12, '{slug}'),
    { value: 'ENG/{slug}', caret: 10 })
})

test('appending to an empty field starts at zero', () => {
  assert.deepEqual(insertToken('', 0, 0, '{type}'), { value: '{type}', caret: 6 })
})

// A caret read before a save shortened the value would slice mid-string or throw.
test('an out-of-range caret clamps to the end of the value', () => {
  assert.deepEqual(insertToken('ENG/', 99, 99, '{id}'), { value: 'ENG/{id}', caret: 8 })
})

test('a backwards selection is normalised rather than dropping text', () => {
  assert.deepEqual(insertToken('abcdef', 4, 2, '{id}'), { value: 'abcd{id}ef', caret: 8 })
})

// An input that has never been focused reports selectionStart 0 — indistinguishable from
// a caret deliberately parked at the start. Inserting at the front of a template the user
// is still reading is the destructive guess, so no caret means append.
test('no caret yet appends rather than inserting at the front', () => {
  assert.deepEqual(insertToken('ENG/{slug}', null, null, '-{id}'),
    { value: 'ENG/{slug}-{id}', caret: 15 })
})

// ── saveRefusal: the server's sentence, addressed to the input that caused it ────

test('a field-scoped refusal keeps both the field and the message', () => {
  assert.deepEqual(
    saveRefusal({ response: { data: { detail: 'Git won’t accept “ENG//x”.', field: 'branch_template' } } }),
    { field: 'branch_template', detail: 'Git won’t accept “ENG//x”.' },
  )
})

test('a refusal with no field falls back to the page-level box', () => {
  assert.deepEqual(saveRefusal({ response: { data: { detail: 'Something broke' } } }),
    { field: '', detail: 'Something broke' })
})

test('a transport failure with no body still says something actionable', () => {
  assert.deepEqual(saveRefusal(new Error('Network Error')),
    { field: '', detail: 'Could not save. Please try again.' })
})

// ── fieldError: one message per input, never two ─────────────────────────────────

test('a save refusal for this field wins over the dry-run', () => {
  const refusal = { field: 'branch_template', detail: 'from the save' }
  assert.equal(fieldError('branch_template', refusal, 'from the preview'), 'from the save')
})

test('a refusal aimed at the other field never leaks into this one', () => {
  const refusal = { field: 'pr_title_template', detail: 'from the save' }
  assert.equal(fieldError('branch_template', refusal, 'from the preview'), 'from the preview')
  assert.equal(fieldError('branch_template', refusal, null), null)
})

test('a valid field has no message at all', () => {
  assert.equal(fieldError('pr_title_template', null, null), null)
})

// ── variablesFor / emptyableTokens: the chip rows come from the response ─────────

const VARS = [
  { token: '{type}', meaning: 'feat, or fix for a bug', can_be_empty: false, in_branch: true, in_pr_title: true },
  { token: '{slug}', meaning: 'the stream name, hyphenated', can_be_empty: true, in_branch: true, in_pr_title: true },
  { token: '{title}', meaning: 'the stream name as written', can_be_empty: true, in_branch: false, in_pr_title: true },
  { token: '{id}', meaning: 'the run’s unique id', can_be_empty: false, in_branch: true, in_pr_title: true },
  { token: '{ticket}', meaning: 'the first ticket’s id', can_be_empty: true, in_branch: true, in_pr_title: true },
]

// {title} keeps its spaces and capitals, so it is a PR title's variable and can never be
// a git ref's. The pane must not offer a chip that the save would refuse.
test('a branch chip row drops the variables the server says are PR-title only', () => {
  assert.deepEqual(variablesFor(VARS, 'branch_template').map(v => v.token),
    ['{type}', '{slug}', '{id}', '{ticket}'])
})

test('a PR-title chip row offers every variable', () => {
  assert.equal(variablesFor(VARS, 'pr_title_template').length, 5)
})

test('an empty variable list yields empty chip rows rather than a guess', () => {
  assert.deepEqual(variablesFor([], 'branch_template'), [])
})

test('the can-be-empty sentence names exactly the tokens the server flagged', () => {
  assert.equal(emptyableTokens(VARS), '{slug}, {title} and {ticket}')
})

test('one emptyable token needs no list punctuation', () => {
  assert.equal(emptyableTokens(VARS.filter(v => v.token === '{slug}')), '{slug}')
})

test('no emptyable tokens means the sentence is not rendered at all', () => {
  assert.equal(emptyableTokens(VARS.filter(v => !v.can_be_empty)), '')
})

test('withIssue: no {ticket} anywhere means one block, not two', () => {
  const p = { branch: branchPreview({ rendered_with_issue: null }), pr_title: { valid: true, rendered: 'feat: X', rendered_with_issue: null } }
  assert.equal(withIssue(p), null)
})

test('withIssue: a field without {ticket} shows its plain render in the with-issue block', () => {
  const p = {
    branch: branchPreview({ rendered: 'feat/x-s58', rendered_with_issue: 'feat/UF-1394-x' }),
    pr_title: { valid: true, rendered: 'feat: X', rendered_with_issue: null },
  }
  assert.deepEqual(withIssue(p), { branch: 'feat/UF-1394-x', prTitle: 'feat: X', commit: null })
})

const saved = (over = {}) => ({
  branch_template: '', pr_title_template: '', commit_template: '',
  require_issue_key: false, issue_key_pattern: '', issue_key_required_in: [], issue_key_suggestion: {},
  ...over,
})

test('withIssue: a commit format with {ticket} shows the keyed commit too', () => {
  const p = {
    branch: branchPreview({ rendered_with_issue: null }),
    pr_title: { valid: true, rendered: 'feat: X', rendered_with_issue: null },
    commit: { valid: true, rendered: 'feat: X', rendered_with_issue: 'UF-1394 feat: X' },
  }
  assert.equal(withIssue(p).commit, 'UF-1394 feat: X')
})

test('variablesFor: a commit message offers only what the server marks in_commit', () => {
  const vars = [
    { token: '{ticket}', in_branch: true, in_pr_title: true, in_commit: true },
    { token: '{slug}', in_branch: true, in_pr_title: true, in_commit: false },
  ]
  assert.deepEqual(variablesFor(vars, 'commit_template').map(v => v.token), ['{ticket}'])
})

test('namingCaption: the pattern while the rule is on', () => {
  const c = namingCaption(saved({ require_issue_key: true, issue_key_pattern: 'UF-\\d+', branch_template: '{ticket}' }))
  assert.deepEqual(c, { text: 'UF-\\d+', warn: false })
})

test('namingCaption: off, after a push was refused for a missing key, warns', () => {
  const n = saved({ branch_template: '{type}/{slug}', issue_key_suggestion: { pattern: 'UF-\\d+', required_in: ['commits'] } })
  assert.deepEqual(namingCaption(n), { text: ASKS_FOR_A_KEY, warn: true })
  assert.equal(ASKS_FOR_A_KEY, 'Off — your repo asks for one')
})

test('namingCaption: otherwise the branch template, or nothing', () => {
  assert.deepEqual(namingCaption(saved({ branch_template: '{type}/{slug}' })), { text: '{type}/{slug}', warn: false })
  assert.equal(namingCaption(saved()), null)
  assert.equal(namingCaption(null), null)
})

test('suggestionOf: none once the rule is on, none for an empty one', () => {
  const s = { pattern: 'UF-\\d+', required_in: ['branch'] }
  assert.deepEqual(suggestionOf(saved({ issue_key_suggestion: s })), s)
  assert.equal(suggestionOf(saved({ require_issue_key: true, issue_key_suggestion: s })), null)
  assert.equal(suggestionOf(saved()), null)
})

test('namingDirty: every field counts; the places compare as a set', () => {
  assert.equal(namingDirty(saved(), saved()), false)
  assert.equal(namingDirty(saved(), saved({ commit_template: '{ticket}:' })), true)
  assert.equal(namingDirty(saved(), saved({ require_issue_key: true })), true)
  assert.equal(
    namingDirty(saved({ issue_key_required_in: ['branch', 'commits'] }), saved({ issue_key_required_in: ['commits', 'branch'] })),
    false,
  )
})
