// Which workspace a page with no explicit id is about (utils/activeWorkspace.ts): the joined one
// the server marks `is_active` — the session's, else its implicit pick — and never an invitation. Found in the 2026-10-18 workspace-scope e2e: a freshly signed-in owner's
// Boxes page said "No active workspace." and offered no "+ Add a box".
//
// The leaf is import-free and is EXECUTED here; the wiring claims are source assertions.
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
const read = (rel) => readFileSync(join(here, rel), 'utf8')
const { transformSync } = createRequire(import.meta.url)('esbuild')
const file = join(mkdtempSync(join(tmpdir(), 'active-workspace-test-')), 'activeWorkspace.mjs')
writeFileSync(file, transformSync(read('../src/utils/activeWorkspace.ts'), { loader: 'ts', format: 'esm' }).code)
const { pickActiveWorkspace } = await import(file)

const ws = (id, status, is_active = false) => ({ id, status, is_active })

test('the session\'s active workspace wins', () => {
  assert.equal(pickActiveWorkspace([ws(1, 'active'), ws(2, 'active', true)]).id, 2)
})

// One rule with the backend: `GET /workspaces/` marks its implicit pick (the most recent invite,
// else the first joined) `is_active` when the session has none, so the page never guesses.
test('the page follows the server\'s mark, never the first joined workspace', () => {
  assert.equal(pickActiveWorkspace([ws(1, 'active'), ws(2, 'active', true)]).id, 2)
  assert.equal(pickActiveWorkspace([ws(1, 'active'), ws(2, 'active')]), null)
  const backend = read('../../../services/backend/devtools/api/workspaces.py')
  assert.match(backend, /api\._implicit_membership\(request\.user\)/)
})

test('an invitation is never the workspace a page is about', () => {
  assert.equal(pickActiveWorkspace([ws(7, 'invited', true), ws(3, 'active', true)]).id, 3)
  assert.equal(pickActiveWorkspace([ws(7, 'invited')]), null)
  assert.equal(pickActiveWorkspace([]), null)
})

test('every workspace page asks the one resolver, not `is_active` alone', () => {
  for (const rel of [
    '../src/hooks/useActiveWorkspaceId.ts',
    '../src/pages/DevToolsPage/WorkspaceBoxes/index.tsx',
    '../src/pages/DevToolsPage/index.tsx',
    '../src/pages/DevToolsPage/TeamTab/index.tsx',
    '../src/design-system/components/WorkspaceSwitcher.tsx',
  ]) {
    const src = read(rel)
    assert.match(src, /pickActiveWorkspace\(/, rel)
    assert.doesNotMatch(src, /w\.is_active && w\.status === 'active'|joined\[0\]/, rel)
  }
})

test('workspace settings read the active workspace through the one hook', () => {
  assert.match(read('../src/pages/DevToolsPage/WorkspaceSettings/index.tsx'), /useActiveWorkspace\(\)/)
})
