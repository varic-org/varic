// Project Settings › Harness: the one place a project's harness (which models run its
// tickets) is changed after the wizard. The wizard promised "change this any time in project
// settings" while no section offered it; a trial-server project stuck on a model its key could
// not run had to be re-pointed through the API by hand (first stranger install, 2026-11-30).
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const read = (p) => readFileSync(join(here, p), 'utf8')

test('harness is a project settings section, listed right after AI', () => {
  const options = read('../src/pages/DevToolsPage/SettingsTab/options.ts')
  assert.match(options, /type Section = 'repository' \| 'providers' \| 'harness' \| 'knowledge'/)
  assert.match(options, /const SECTIONS: Section\[\] = \['repository', 'providers', 'harness', 'knowledge'/)
  const index = read('../src/pages/DevToolsPage/SettingsTab/index.tsx')
  assert.match(index, /\{ id: 'providers', label: 'AI' \},\n\s*\{ id: 'harness', label: 'Harness', caption: harnessName \|\| undefined \}/)
  assert.match(index, /section === 'harness' \? 'Harness'/)
})

test('the section mounts the one harness picker, scoped to the project, and keeps the nav caption in step', () => {
  const index = read('../src/pages/DevToolsPage/SettingsTab/index.tsx')
  assert.match(index, /import HarnessSection from '\.\.\/Harness\/HarnessSection'/)
  assert.match(index, /<HarnessSection projectId=\{projectId\} workspaceId=\{workspaceId\} savedHarnessId=\{harnessId \|\| null\}/)
  assert.match(index, /onAssigned=\{\(id, name\) => \{ setHarnessId\(id\); setHarnessName\(name \|\| null\) \}\}/)
  assert.match(index, /setHarnessId\(p\.harness_id \?\? ''\)/, 'read from the project, "" = none of its own')
  // HarnessSection saves a project pick through the project PATCH, nothing else.
  const section = read('../src/pages/DevToolsPage/Harness/HarnessSection.tsx')
  assert.match(section, /projectId !== null \? \(h: string\) => devtoolsService\.updateProjectHarness\(projectId, h\)/)
})

test('the wizard names the place it can be changed', () => {
  const steps = read('../src/pages/ProjectsPage/ProjectModal/steps.tsx')
  assert.match(steps, /You can change this any time in project Settings › Harness\./)
})
