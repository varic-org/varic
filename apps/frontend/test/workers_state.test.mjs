// The Workers page answers one question: which of my boxes is actually there?
//
// The failure this file exists to prevent is the one the whole epic exists to prevent —
// a row that is BLANK where the answer should be. A box that has never checked in looks
// identical to a box that checked in and reported nothing, unless the decision says so
// in words. Same for a disabled box: "no work is happening here" must be a sentence, not
// an absence.
//
// Run: node --test test/workers_state.test.mjs

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'workers-state-'))
const src = readFileSync(join(here, '../src/pages/DevToolsPage/SettingsTab/workersState.ts'), 'utf8')
writeFileSync(join(outDir, 'workersState.mjs'), transformSync(src, { loader: 'ts', format: 'esm' }).code)
const { workerRow, fleetMessage } = await import(join(outDir, 'workersState.mjs'))

const NOW = Date.parse('2026-09-24T12:00:00Z')

const box = (over = {}) => ({
  id: 1,
  name: 'varic-hetzner',
  enabled: true,
  work_kinds: ['setup'],
  max_concurrent: 1,
  last_seen_at: null,
  observed_at: null,
  agent_version: '',
  container_runtime: '',
  runtime_version: '',
  disk_free_gb: 0,
  workspace_root: '',
  isolation: {},
  last_error: '',
  ...over,
})

test('a box that has never checked in SAYS so — never a blank row', () => {
  const r = workerRow(box(), NOW)
  assert.equal(r.status, 'Never connected')
  assert.equal(r.statusTone, 'muted')
  assert.equal(r.lastSeen, 'Never')
  assert.equal(r.runtime, '—')
  assert.equal(r.disk, '—')
  assert.equal(r.note, 'Install the host agent on this machine with the token above.')
})

test('a box seen inside the check-in window is online, with its measured facts', () => {
  const r = workerRow(
    box({
      last_seen_at: '2026-09-24T11:59:30Z',
      observed_at: '2026-09-24T11:59:30Z',
      container_runtime: 'docker',
      runtime_version: '28.4.0',
      disk_free_gb: 412,
    }),
    NOW,
  )
  assert.equal(r.status, 'Online')
  assert.equal(r.statusTone, 'success')
  assert.equal(r.lastSeen, 'just now')
  assert.equal(r.runtime, 'docker 28.4.0')
  assert.equal(r.disk, '412 GB free')
})

test('past three check-ins of silence it is offline, and the row says how long', () => {
  const r = workerRow(box({ last_seen_at: '2026-09-24T11:48:00Z' }), NOW)
  assert.equal(r.status, 'Offline')
  assert.equal(r.statusTone, 'danger')
  assert.equal(r.lastSeen, '12m ago')
})

test('the last-seen stamp is coarsened to 5 minutes, so the boundary is generous', () => {
  // A live box writes last_seen_at at most once per 5 minutes. A 3-minute liveness
  // window would therefore call a perfectly healthy box offline most of the time.
  assert.equal(workerRow(box({ last_seen_at: '2026-09-24T11:54:30Z' }), NOW).status, 'Online')
  assert.equal(workerRow(box({ last_seen_at: '2026-09-24T11:52:00Z' }), NOW).status, 'Offline')
})

test('a disabled box says why nothing is happening, even while it is polling', () => {
  const r = workerRow(box({ enabled: false, last_seen_at: '2026-09-24T11:59:30Z' }), NOW)
  assert.equal(r.status, 'Disabled')
  assert.equal(r.statusTone, 'muted')
  assert.equal(r.note, 'This worker is connected but disabled — it is claiming no work.')
})

test('a reported error is the note, and it outranks the boilerplate', () => {
  const r = workerRow(
    box({ last_seen_at: '2026-09-24T11:59:30Z', last_error: 'no container runtime found' }),
    NOW,
  )
  assert.equal(r.note, 'no container runtime found')
})

test('a box with no work kinds is told so — a box that claims nothing is the silent case', () => {
  const r = workerRow(box({ work_kinds: [], last_seen_at: '2026-09-24T11:59:30Z' }), NOW)
  assert.equal(r.note, 'No work kinds assigned — this worker will never claim anything.')
  assert.equal(r.kinds, 'none')
})

test('older silences round to hours and days rather than four-digit minutes', () => {
  assert.equal(workerRow(box({ last_seen_at: '2026-09-24T09:00:00Z' }), NOW).lastSeen, '3h ago')
  assert.equal(workerRow(box({ last_seen_at: '2026-09-20T12:00:00Z' }), NOW).lastSeen, '4d ago')
})

test('a partial observation never prints half a runtime string', () => {
  const r = workerRow(box({ last_seen_at: '2026-09-24T11:59:30Z', container_runtime: 'podman' }), NOW)
  assert.equal(r.runtime, 'podman')
})

test('403 says this is varic staff’s deployment-wide view, never "only an admin" to an owner', () => {
  // Real box e2e #2: a workspace owner read "Only an admin can see every box" — they ARE an
  // admin, of their workspace. The fleet is the deployment's, so say whose view it is.
  const msg = fleetMessage(403)
  assert.equal(msg, 'All workers is a view for varic staff: every worker, in every workspace. Your workspace’s workers are under Worker.')
  assert.doesNotMatch(msg, /only an admin/i)
  assert.doesNotMatch(msg, /deployment|runner/i)
  assert.equal(fleetMessage(500), "Couldn't load the workers. Refresh to try again.")
  assert.equal(fleetMessage(0), null)
})

test('409 is NOT SIGNED IN — the honest absence, not an empty list and not a failure', () => {
  // The desktop app with no varic.ai session has nothing behind it, so there are no boxes
  // to have. Drawing an empty list would be a page for machines that were never possible;
  // a red error would tell the reader to report a bug about a working state.
  const msg = fleetMessage(409)
  assert.match(msg, /not signed in/)
  assert.doesNotMatch(msg, /deployment|runner|fleet/i)
  assert.notEqual(msg, fleetMessage(500))
})
