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

test('Workspace settings › Model draws the workspace’s model field', () => {
  const ws = read('pages/DevToolsPage/WorkspaceSettings/index.tsx')
  assert.match(ws, /model: 'Model'/)
  assert.match(ws, /section === 'model' && \(!workspace \? loading : <ScopeModelField key=\{workspace\.id\} scope=\{\{ workspaceId: workspace\.id \}\} \/>\)/)
})

test('each scope saves its pick through its own PATCH, nothing else', () => {
  const field = read('components/ScopeModelField.tsx')
  assert.match(field, /devtoolsService\.updateProjectModel\(projectId, next\)/)
  assert.match(field, /devtoolsService\.setWorkspaceModel\(workspaceId!, next\)/)
  assert.match(read('services/devtoolsService/projectsApi.ts'), /api\.patch\(`\/api\/devtools\/projects\/\$\{projectId\}\/`, \{ model \}\)/)
  assert.match(read('services/devtoolsService/workspacesApi.ts'), /api\.patch\(`\/api\/devtools\/workspaces\/\$\{id\}\/`, \{ model \}\)/)
})

test('the wizard’s model field says what the project’s model is, never calling it a default', () => {
  const wizard = read('pages/ProjectsPage/ProjectModal/ModelField.tsx')
  assert.match(wizard, /<Field label="Model" required helperText=\{modelHelper\('project'\)\}/)
  assert.match(read('components/ScopeModelField.tsx'),
    /`Pre-selected in this \$\{scope\}'s pickers\. You can change it any time, and use any other model anywhere\.`/)
  assert.doesNotMatch(wizard + read('components/ScopeModelField.tsx'), /\b[Dd]efault\b(?!')/)
})
