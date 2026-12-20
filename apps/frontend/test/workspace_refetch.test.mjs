// The desktop shell TELLS the page when the team page closes or signs out (cloud-changed,
// apps/desktop/lib/cloudview.js) instead of reloading it: a reload is the whole
// window going blank and drawing again. So every list read for the active workspace reads
// again IN PLACE on that event — what is on screen stays until the new answer lands.
//
// Source assertions: this app has no component test runner.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const read = (rel) => readFileSync(join(here, rel), 'utf8')

test('the active workspace is read again after a rename here or when the shell says it changed, keeping what is shown', () => {
  const src = read('../src/hooks/useActiveWorkspaceId.ts')
  assert.match(src, /onCloudChanged\?\.\(read\)/)
  assert.match(src, /addEventListener\(WORKSPACES_CHANGED, read\)/)
  assert.match(src, /return \(\) => \{ live = false; window\.removeEventListener\(WORKSPACES_CHANGED, read\); off\?\.\(\) \}/, 'unsubscribed on unmount')
  assert.doesNotMatch(src, /setWs\(undefined\)/, 'a re-read never goes back to "loading"')
})

test('workspace settings read the one hook, so they follow a switch too', () => {
  const src = read('../src/pages/DevToolsPage/WorkspaceSettings/index.tsx')
  assert.match(src, /useActiveWorkspace\(\)/)
  assert.doesNotMatch(src, /listWorkspaces\(/)
})

test('the project list reads its own projects again on the event, without a loading flash', () => {
  const src = read('../src/pages/ProjectsPage.tsx')
  const quiet = src.match(/const quiet = \(\) => \{([^\n]*)\}\n\s*return window\.varic\?\.onCloudChanged\?\.\(quiet\)/)
  assert.ok(quiet, 'subscribed, and unsubscribed on unmount')
  assert.match(quiet[1], /listProjects\(\)/)
  assert.doesNotMatch(quiet[1], /setLoading/)
})

test('nothing on the page reloads it for a data change', () => {
  for (const rel of ['../src/hooks/useActiveWorkspaceId.ts', '../src/pages/ProjectsPage.tsx', '../src/pages/DevToolsPage/AgentsLocalTab/index.tsx']) {
    assert.doesNotMatch(read(rel), /location\.reload\(/, rel)
  }
})

test('the switcher reads its workspaces again after a rename here or a shell change', () => {
  const src = read('../src/components/WorkspaceSwitcher/index.tsx')
  assert.match(src, /window\.addEventListener\(WORKSPACES_CHANGED, read\)/)
  assert.match(src, /const off = window\.varic\?\.onCloudChanged\?\.\(read\)/)
  assert.match(src, /window\.removeEventListener\(WORKSPACES_CHANGED, read\); off\?\.\(\)/, 'unsubscribed on unmount')
  const pane = read('../src/pages/DevToolsPage/TeamTab/WorkspacePane.tsx')
  assert.match(pane, /patchWorkspace\([\s\S]*?\.then\(\(\) => \{[^}]*window\.dispatchEvent\(new Event\(WORKSPACES_CHANGED\)\)/, 'dispatched after a saved PATCH only')
  assert.match(read('../src/utils/activeWorkspace.ts'), /WORKSPACES_CHANGED = 'varic:workspaces-changed'/)
})
