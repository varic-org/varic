// Switching project on the Setup tab showed the previous project's setup (run 4, 2026-10-24):
// the tab was not keyed by project, so its thread, status, choice and refs carried over to B.
// Keyed by project, every switch mounts it fresh — the draft reset it once needed is gone.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const read = (p) => readFileSync(join(here, '../src/pages/DevToolsPage', p), 'utf8')

test('the Setup tab is mounted fresh for each project', () => {
  assert.match(read('capabilityPanels.tsx'), /<HowToRunTab key=\{projectId\}/)
})

test('no per-project reset is left inside the tab to fall out of step with the key', () => {
  assert.doesNotMatch(read('HowToRunTab/index.tsx'), /setDraft\(''\) \}, \[projectId\]/)
})
