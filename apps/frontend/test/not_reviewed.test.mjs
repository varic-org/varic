// A finished ticket whose review could not run is still Done, and says it was not
// reviewed. And a crew's "X writes · Y reviews" line names the model that will review,
// which is the bughunter's own model when the crew pins one.
//
// Pure-logic tests in the frontend's `node --test test/` convention.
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
const out = mkdtempSync(join(tmpdir(), 'not-reviewed-test-'))
const read = src => readFileSync(join(here, src), 'utf8')
const load = async (src, name) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(read(src), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}
const { notReviewed, unreviewedCount, whereTheWorkIs } = await load('../src/pages/DevToolsPage/TicketsTab/utils.ts', 'utils.mjs')
const { reviewerModel, crewDescription } = await load('../src/pages/DevToolsPage/Harness/reviewer.ts', 'reviewer.mjs')

const t = (status, extra = {}) => ({ id: 'S1-001', status, ...extra })
const WHY = 'Google says this key has no quota for this (429).'

test('a done ticket with a review note was not reviewed', () => {
  assert.equal(notReviewed(t('done', { review_note: WHY })), true)
})

test('a done ticket with no note, or from a backend that does not send one, was', () => {
  assert.equal(notReviewed(t('done', { review_note: '' })), false)
  assert.equal(notReviewed(t('done')), false)
})

test('only a done ticket reads as not reviewed', () => {
  for (const status of ['ready', 'queued', 'in_progress', 'blocked']) {
    assert.equal(notReviewed(t(status, { review_note: WHY })), false, status)
  }
})

test('the board counts the tickets that were not reviewed', () => {
  const rows = [t('done', { review_note: WHY }), t('done'), t('blocked', { review_note: WHY }), t('done', { review_note: 'x' })]
  assert.equal(unreviewedCount(rows), 2)
  assert.equal(unreviewedCount([]), 0)
})

test('the card says Done — not reviewed with the reason, in amber, and stays in Done', () => {
  const card = read('../src/pages/DevToolsPage/TicketsTab/TicketCard.tsx')
  assert.match(card, /notReviewed\(ticket\) && \(/)
  assert.match(card, /Done — not reviewed/)
  assert.match(card, /\{ticket\.review_note\}/)
  assert.match(card, /colors\.warn\b/)
  // A settled Done card is dimmed to 35%; this one is not, or the amber would be too.
  assert.match(card, /const isDone\s+= ticket\.status === 'done' && !deliveryFailed\(ticket\) && !notReviewed\(ticket\)/)
})

test('the panel shows the whole reason', () => {
  const panel = read('../src/pages/DevToolsPage/TicketsTab/SidePanel.tsx')
  assert.match(panel, /notReviewed\(ticket\) && \(/)
  assert.match(panel, /Done — not reviewed/)
  assert.match(panel, /whiteSpace="pre-wrap"[^\n]*\n\s*\{ticket\.review_note\}/)
})

test('the panel says where the work is, and claims a pull request only when there is one', () => {
  const pr = 'https://github.com/o/r/pull/7'
  assert.match(whereTheWorkIs(t('done', { delivery_state: 'delivered', pr_url: pr })), /in the pull request/)
  assert.match(whereTheWorkIs(t('done', { delivery_state: '', runner_branch: 'feat/x' })), /on the branch below\. No pull request was opened/)
  assert.match(whereTheWorkIs(t('done')), /^No pull request was opened/)
  // A failed or unfinished delivery outranks a pull request an earlier run opened.
  assert.match(whereTheWorkIs(t('done', { delivery_state: 'failed', pr_url: pr })), /was not delivered/)
  assert.match(whereTheWorkIs(t('done', { delivery_state: 'pending', pr_url: pr })), /when the whole run finishes/)
  const panel = read('../src/pages/DevToolsPage/TicketsTab/SidePanel.tsx')
  assert.match(panel, /\{whereTheWorkIs\(ticket\)\}/)
  assert.doesNotMatch(panel, /delivered as it is/)
})

test('the board and the workstream header count it beside the done count', () => {
  const board = read('../src/pages/DevToolsPage/TicketsTab/index.tsx')
  assert.match(board, /\{unreviewed\} not reviewed/)
  // Still counted done: the done count does not subtract it.
  assert.match(board, /const doneCount = tickets\.filter\(t => t\.status === 'done' && !deliveryFailed\(t\)\)\.length/)
  const shell = read('../src/pages/DevToolsPage/shell.tsx')
  assert.match(shell, /\{selectedStreamObj\.unreviewed_count\} not reviewed/)
})

test('a crew with no reviewer of its own is reviewed by its review model', () => {
  assert.equal(reviewerModel({ review_model: 'gemini-3.1-pro', agent_models: {} }), 'gemini-3.1-pro')
  assert.equal(reviewerModel({ review_model: 'gemini-3.1-pro', agent_models: { sherlock: 'claude-sonnet-5-5' } }), 'gemini-3.1-pro')
})

test('a crew that pins its bughunter is reviewed by that model, whatever the review model says', () => {
  // A copy of "Claude + Gemini" made before the built-in stopped pinning it.
  const copy = { review_model: 'gemini-3.1-pro', agent_models: { bughunter: 'claude-sonnet-5-5' } }
  assert.equal(reviewerModel(copy), 'claude-sonnet-5-5')
})

test('the crew list names the model that will review', () => {
  const library = read('../src/pages/DevToolsPage/Harness/HarnessLibrary.tsx')
  assert.match(library, /modelName\(models, reviewerModel\(h\)\)\} reviews/)
  assert.doesNotMatch(library, /modelName\(models, h\.review_model\)\} reviews/)
})

const VENDOR = { 'claude-sonnet-5-5': 'Claude', 'gemini-3.1-pro': 'Gemini', 'gpt-6.2-sol': 'ChatGPT' }
const vendorOf = id => VENDOR[id]
const crew = (description, review_model, agent_models = {}) => ({ description, worker_model: 'claude-sonnet-5-5', review_model, agent_models })

test('a copy that kept "Claude writes, Gemini reviews." but reviews on Claude says Claude reviews', () => {
  const copy = crew('Claude writes, Gemini reviews.', 'gemini-3.1-pro', { bughunter: 'claude-sonnet-5-5' })
  assert.equal(crewDescription(copy, vendorOf), 'Claude writes, Claude reviews.')
})

test('the built-in and a copy made since keep the sentence, because it is true of them', () => {
  assert.equal(crewDescription(crew('Claude writes, Gemini reviews.', 'gemini-3.1-pro'), vendorOf), 'Claude writes, Gemini reviews.')
  assert.equal(crewDescription(crew('Claude writes, ChatGPT reviews.', 'gpt-6.2-sol', { sherlock: 'claude-sonnet-5-5' }), vendorOf), 'Claude writes, ChatGPT reviews.')
})

test('a description a person wrote is shown as written', () => {
  for (const own of ['My careful crew', 'Sonnet writes, Sonnet reviews. No extra passes.', 'Claude writes, ChatGPT hunts bugs and reviews, Gemini maps, Claude arbitrates.', '']) {
    assert.equal(crewDescription(crew(own, 'gemini-3.1-pro', { bughunter: 'claude-sonnet-5-5' }), vendorOf), own)
  }
})

test('a model the catalog does not know leaves the stored sentence alone', () => {
  const copy = crew('Claude writes, Gemini reviews.', 'some-local-model')
  assert.equal(crewDescription(copy, vendorOf), 'Claude writes, Gemini reviews.')
})

test('the crew list shows the description through that rule', () => {
  const library = read('../src/pages/DevToolsPage/Harness/HarnessLibrary.tsx')
  assert.match(library, /\{crewDescription\(h, vendorOf\)\}/)
})
