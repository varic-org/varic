// A project's model and a workspace's model are each set in one place: Project Settings › AI and
// Workspace settings › Model, both through the one field, each saved by its own PATCH. The
// wizard's model field says the same thing about what the model is.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const read = (p) => readFileSync(join(here, '../src/', p), 'utf8')

test('Project Settings › AI opens on the project’s model field; there is no Harness section', () => {
  assert.match(read('pages/DevToolsPage/SettingsTab/ProjectAISection.tsx'), /<ScopeModelField scope=\{\{ projectId \}\} \/>/)
  assert.doesNotMatch(read('pages/DevToolsPage/SettingsTab/options.ts'), /'harness'/)
  assert.doesNotMatch(read('pages/DevToolsPage/SettingsTab/index.tsx'), /Harness/)
})

test('Workspace settings › Pre-selected model draws the workspace’s model field', () => {
  const ws = read('pages/DevToolsPage/WorkspaceSettings/index.tsx')
  assert.match(ws, /model: 'Pre-selected model'/)
  assert.match(ws, /section === 'model' && \(!workspace \? loading : <ScopeModelField key=\{workspace\.id\} scope=\{\{ workspaceId: workspace\.id \}\} \/>\)/)
})

test('each scope saves its pick through its own PATCH, nothing else', () => {
  const field = read('components/ScopeModelField.tsx')
  assert.match(field, /devtoolsService\.updateProjectModel\(projectId, next\)/)
  assert.match(field, /devtoolsService\.setWorkspaceModel\(workspaceId!, next\)/)
  assert.match(read('services/devtoolsService/projectsApi.ts'), /api\.patch\(`\/api\/devtools\/projects\/\$\{projectId\}\/`, \{ model \}\)/)
  assert.match(read('services/devtoolsService/workspacesApi.ts'), /api\.patch\(`\/api\/devtools\/workspaces\/\$\{id\}\/`, \{ model \}\)/)
})

test('the model is "Pre-selected model", with a note that any model can be picked anywhere', () => {
  const wizard = read('pages/ProjectsPage/ProjectModal/ModelField.tsx')
  const field = read('components/ScopeModelField.tsx')
  assert.match(field, /export const MODEL_LABEL = 'Pre-selected model'/)
  assert.match(field, /'You can switch to any model at any time, in any chat or agent\.'/)
  assert.match(field, /`New chats and agents \$\{scope === 'project' \? 'in this project' : 'outside a project'\} start on this model\.`/)
  assert.match(field, /<ModelNote scope=\{projectId !== null \? 'project' : 'workspace'\} \/>/)
  assert.match(wizard, /<ModelNote scope="project" \/>/)
  assert.doesNotMatch(wizard + field, /(?<!fg\.)\b[Dd]efault\b/)
})
