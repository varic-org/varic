// A running ticket can be stopped from its card and its panel: when the control is
// offered, and what it says while the runner has been asked and has not answered yet.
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
const out = mkdtempSync(join(tmpdir(), 'ticket-stop-test-'))
const load = async (src, name) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(readFileSync(join(here, src), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}
const { canStop, stopState } = await load('../src/pages/DevToolsPage/TicketsTab/utils.ts', 'utils.mjs')

const t = (status, extra = {}) => ({ id: 'S1-001', status, ...extra })

test('Stop is offered on a queued or running ticket and on nothing else', () => {
  assert.equal(canStop(t('in_progress')), true)
  assert.equal(canStop(t('queued')), true)
  for (const status of ['ready', 'blocked', 'done']) assert.equal(canStop(t(status)), false, status)
})

test('a running ticket reads Stop until it is pressed', () => {
  assert.deepEqual(stopState(t('in_progress'), false), { label: 'Stop', busy: false })
})

test('once pressed it reads Stopping… and cannot be pressed again', () => {
  assert.deepEqual(stopState(t('in_progress'), true), { label: 'Stopping…', busy: true })
})

test('the server saying a stop is pending is enough: the board poll and a reload both show it', () => {
  assert.deepEqual(stopState(t('in_progress', { stop_requested: true }), false), { label: 'Stopping…', busy: true })
})

test('a backend that does not send the field reads as not stopping', () => {
  assert.deepEqual(stopState(t('in_progress', { stop_requested: undefined }), false), { label: 'Stop', busy: false })
})

test('the service posts to the ticket stop route with the project', async () => {
  const src = readFileSync(join(here, '../src/services/devtoolsService/ticketsApi.ts'), 'utf8')
  assert.match(src, /stopTicket: \(ticketId: string, projectId: number\)/)
  assert.match(src, /api\.post\(`\/api\/devtools\/tickets\/\$\{ticketId\}\/stop\/`, \{\}, \{ params: \{ project_id: projectId \} \}\)/)
})
