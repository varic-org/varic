// Push under a different name: what a ticket whose work was not delivered says, and which
// action leads (`deliveryFailure.ts`, pure). The kind is the server's; the board never
// sniffs GitHub's text.
//
// Run: node --test apps/frontend/test/delivery_failure.test.mjs

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'delivery-failure-test-'))
const src = readFileSync(join(here, '../src/pages/DevToolsPage/TicketsTab/deliveryFailure.ts'), 'utf8')
writeFileSync(join(out, 'm.mjs'), transformSync(src, { loader: 'ts', format: 'esm' }).code)
const { failureFace, failureHints, firstServerLine, startingName, canSubmit, renameOutcome, ISSUE_KEYS_HREF } =
  await import(join(out, 'm.mjs'))

const OWN = 'runner/feat/add-height-s5'
const NEW = 'feat/UF-1234-add-height'
const row = (over = {}) => ({
  id: 'S5-001', status: 'done', delivery_state: 'failed', delivery_note: 'git push of x failed: fatal',
  delivery_failure_kind: 'branch_refused', delivery_server_text: 'Branch name "x" is not allowed.\n(pre-receive hook declined)',
  delivery_tried_name: OWN, delivery_pending_name: '', runner_branch: '', pr_url: '', ...over,
})

test('a refused name leads with the rename and shows what GitHub said', () => {
  const f = failureFace(row(), OWN)
  assert.equal(f.lead, 'GitHub refused the branch name.')
  assert.deepEqual([f.primary, f.secondary, f.showsText, f.primarySolid], ['rename', 'retry', true, true])
})

test('a refused push with no word about the name leads with retry, rename second', () => {
  const f = failureFace(row({ delivery_failure_kind: 'push_refused' }), OWN)
  assert.deepEqual([f.lead, f.primary, f.secondary], ['GitHub refused the push.', 'retry', 'rename'])
})

test('sign-in, network and pull request failures retry; sign-in offers reconnect', () => {
  assert.deepEqual(
    ['auth', 'network', 'pull_request'].map(k => { const f = failureFace(row({ delivery_failure_kind: k }), OWN); return [f.primary, f.secondary, f.showsText] }),
    [['retry', 'reconnect', false], ['retry', null, false], ['retry', null, true]],
  )
})

test('a legacy job keeps its own note and the quiet retry', () => {
  const f = failureFace(row({ delivery_failure_kind: '' }), OWN)
  assert.deepEqual([f.lead, f.primary, f.secondary, f.primarySolid, f.showsText], ['git push of x failed: fatal', 'retry', null, false, false])
})

test('pushing under the new name shows it and offers nothing', () => {
  const f = failureFace(row({ delivery_pending_name: NEW }), OWN)
  assert.deepEqual([f.lead, f.name, f.tail, f.primary, f.pushing], ['Pushing as ', NEW, '…', null, true])
})

test('refused again under the new name says so', () => {
  const f = failureFace(row({ delivery_tried_name: NEW }), OWN)
  assert.deepEqual([f.lead, f.name, f.tail, f.primary], ['GitHub refused ', NEW, ' too.', 'rename'])
})

test('a Workstream on a branch the person chose is never offered the rename', () => {
  assert.deepEqual([failureFace(row(), OWN, false).primary, failureFace(row(), OWN, false).secondary], ['retry', null])
})

test('hints by kind, and the count when several tickets go as one pull request', () => {
  assert.deepEqual(failureHints('branch_refused', 3), [
    'Retrying pushes the same name, so it will be refused again.',
    'This delivers all 3 undelivered tickets in this Workstream as one pull request.',
  ])
  assert.deepEqual(failureHints('network', 1), ['Check this computer’s connection, then retry.'])
})

test('the card shows the first line GitHub said', () => {
  assert.equal(firstServerLine('\nBranch name "x" is not allowed.\nmore'), 'Branch name "x" is not allowed.')
})

test('the editor starts from the name GitHub refused last', () => {
  assert.equal(startingName(row({ delivery_tried_name: NEW }), OWN), NEW)
  assert.equal(startingName(row({ delivery_tried_name: '' }), OWN), OWN)
})

test('the push is pressable only for a changed, checked, valid name and pattern', () => {
  const ok = { name: NEW, startName: OWN, checking: false, nameError: null, patternOn: false, patternError: null, sending: false }
  assert.equal(canSubmit(ok), true)
  assert.equal(canSubmit({ ...ok, name: OWN }), false)
  assert.equal(canSubmit({ ...ok, checking: true }), false)
  assert.equal(canSubmit({ ...ok, nameError: 'no' }), false)
  assert.equal(canSubmit({ ...ok, patternOn: true, patternError: 'bad' }), false)
  assert.equal(canSubmit({ ...ok, patternOn: false, patternError: 'bad' }), true)
})

test('the outcome line: delivered with its pull request, never a pattern it cannot vouch for', () => {
  assert.equal(renameOutcome(NEW, row({ delivery_pending_name: NEW }), null), null)
  assert.deepEqual(
    renameOutcome(NEW, row({ delivery_state: 'delivered', pr_url: 'https://github.com/o/r/pull/42' }), '{type}/UF-1234-{slug}'),
    { ok: true, message: `Delivered as ${NEW}. Pull request #42 is open.` },
  )
  assert.deepEqual(renameOutcome(NEW, row({ delivery_state: 'delivered' }), null), { ok: true, message: `Delivered as ${NEW}.` })
})

test('the outcome line says "refused too" only when the name was refused', () => {
  assert.deepEqual(
    renameOutcome(NEW, row({ delivery_tried_name: NEW }), '{type}/{slug}'),
    { ok: false, message: `GitHub refused ${NEW} too. The pattern was not saved.` },
  )
  assert.deepEqual(
    renameOutcome(NEW, row({ delivery_failure_kind: 'push_refused', delivery_tried_name: NEW }), null),
    { ok: false, message: `GitHub refused ${NEW} too.` },
  )
  const taken = `GitHub already has a branch named ${NEW}. Pick another name.`
  assert.deepEqual(
    renameOutcome(NEW, row({ delivery_failure_kind: 'name_taken', delivery_tried_name: NEW, delivery_note: taken }), '{type}/{slug}'),
    { ok: false, message: `${taken} The pattern was not saved.` },
  )
  assert.deepEqual(
    renameOutcome(NEW, row({ delivery_failure_kind: 'pull_request', delivery_tried_name: '' }), null),
    { ok: false, message: `Pushed as ${NEW}, but the pull request didn’t open. Retry delivery to open it.` },
  )
  assert.deepEqual(
    renameOutcome(NEW, row({ delivery_failure_kind: 'auth', delivery_tried_name: '' }), null),
    { ok: false, message: 'Not delivered: GitHub didn’t accept Varic’s sign-in for this repository.' },
  )
  assert.deepEqual(
    renameOutcome(NEW, row({ delivery_failure_kind: 'other', delivery_tried_name: '', delivery_note: 'fatal: odd' }), null),
    { ok: false, message: 'Not delivered: fatal: odd' },
  )
})

test('a name already taken says so, leads with the rename and never offers the same push', () => {
  const taken = `A branch named ${NEW} already exists on this computer. Pick another name.`
  const f = failureFace(row({ delivery_failure_kind: 'name_taken', delivery_tried_name: NEW, delivery_note: taken }), OWN)
  assert.deepEqual([f.lead, f.name, f.primary, f.secondary, f.showsText], [taken, undefined, 'rename', null, false])
})

test('a commit-message refusal offers no rename or retry: it leads to Naming', () => {
  const face = failureFace(row({ delivery_failure_kind: 'commit_refused' }), OWN)
  assert.equal(face.lead, 'GitHub refused a commit message.')
  assert.equal(face.primary, 'naming')
  assert.equal(face.secondary, null)
  assert.equal(face.showsText, true)
  assert.match(failureHints('commit_refused', 1)[0], /same commits/)
  assert.equal(ISSUE_KEYS_HREF, '/devtools?tab=settings&section=naming&focus=issue-keys')
})

test('a branch-name refusal still leads with the rename, retry second', () => {
  const face = failureFace(row({ delivery_failure_kind: 'branch_refused' }), OWN)
  assert.deepEqual([face.primary, face.secondary], ['rename', 'retry'])
})
