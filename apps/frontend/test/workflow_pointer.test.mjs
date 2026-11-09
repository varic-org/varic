// The Pointer helpers — the ONE shared place that decides which workflow row is the
// built-in "Extension builds" surface, what it is called, and how its machine-parks read.
//
// Keyed on the TRIGGER, not seed_key: neither plane's wire rows carry seed_key (the
// plumbing round's ratified filter decision), and the trigger key is the same predicate
// the backend fires builds with. `kind === 'default'` keeps a user's own copy of the
// graph under the user's own name.
//
// Pure-logic tests in the frontend's `node --test test/` convention (see trace.test.mjs):
// esbuild strips the types and node's built-in runner executes. workflowPointer.ts is a
// LEAF — no react, no service layer — precisely so this is testable at all.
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
const out = mkdtempSync(join(tmpdir(), 'workflow-pointer-test-'))

const load = async (src, name) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(readFileSync(join(here, src), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const { isPointerDef, defDisplayName, pointerStatusLabel, POINTER_DISPLAY_NAME } =
  await load('../src/pages/DevToolsPage/WorkflowsTab/workflowPointer.ts', 'workflowPointer.mjs')

const pointerDef = (over = {}) => ({
  id: 1000007,
  name: 'Varic Pointer',
  kind: 'default',
  nodes: [
    { id: 'start', type: 'trigger', config: { cfg: { trigger: 'extension.build' } } },
    { id: 'queue', type: 'queue_changes', config: { cfg: {} } },
  ],
  ...over,
})

// ─── which row is the built-in ──────────────────────────────────────────────────

test('the merged default with the extension trigger is the Pointer', () => {
  assert.equal(isPointerDef(pointerDef()), true)
})

test("a user's own copy of the graph is NOT the built-in", () => {
  assert.equal(isPointerDef(pointerDef({ kind: 'user' })), false)
})

test('a default on any other trigger is not the Pointer', () => {
  const def = pointerDef({
    nodes: [{ id: 'start', type: 'trigger', config: { cfg: { trigger: 'manual.pr' } } }],
  })
  assert.equal(isPointerDef(def), false)
})

test('a flat legacy trigger config still reads (same tolerance as triggerChip)', () => {
  const def = pointerDef({
    nodes: [{ id: 'start', type: 'trigger', config: { trigger: 'extension.build' } }],
  })
  assert.equal(isPointerDef(def), true)
})

test('a triggerless graph is not the Pointer', () => {
  assert.equal(isPointerDef(pointerDef({ nodes: [] })), false)
})

// ─── the display rename (display-only; the stored name is untouched) ────────────

test('the Pointer row displays as "Extension builds"', () => {
  assert.equal(defDisplayName(pointerDef()), POINTER_DISPLAY_NAME)
  assert.equal(POINTER_DISPLAY_NAME, 'Extension builds')
})

test('every other workflow keeps its own name', () => {
  assert.equal(defDisplayName(pointerDef({ kind: 'user', name: 'My builds' })), 'My builds')
})

// ─── machine-park wording ───────────────────────────────────────────────────────

test("a Pointer park reads 'Waiting to start', never bare 'Waiting'", () => {
  assert.equal(pointerStatusLabel('awaiting_approval'), 'Waiting to start')
})

test('every other status defers to the ordinary label', () => {
  assert.equal(pointerStatusLabel('done'), null)
  assert.equal(pointerStatusLabel('running'), null)
  assert.equal(pointerStatusLabel('failed'), null)
})
