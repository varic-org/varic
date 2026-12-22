// A workflow's GitHub steps pick from the workspace's GitHub: no connection select, no typed owner/name.
// Run: npm test -w apps/frontend
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const read = p => readFileSync(new URL(p, import.meta.url), 'utf8')
const FORMS = read('../src/pages/DevToolsPage/WorkflowsTab/formsData.tsx')
const APPLY = read('../src/pages/DevToolsPage/WorkflowsTab/inspectorApply.ts')

test('the GitHub action and read forms pick the repository from the shared picker', () => {
  assert.doesNotMatch(FORMS, /choose a GitHub connection/)
  assert.doesNotMatch(FORMS, /placeholder="owner\/name/)
  assert.equal(FORMS.match(/ghRepoField\(ctx, (true|false)\)/g).length, 2)
  assert.match(FORMS, /<RepoPicker host="github" repos=\{ghRepos\}/)
})

test('a GitHub step acts with the workspace connection without being asked which', () => {
  assert.equal(APPLY.match(/ghConns\.find\(c => String\(c\.id\) === connId\) \?\? ghConns\[0\]/g).length, 2)
  assert.equal(APPLY.match(/connection: conn \? String\(conn\.id\) : ''/g).length, 2)
})

test('while the workspace GitHub is still loading, the field says so and never “not connected”', () => {
  const field = FORMS.slice(FORMS.indexOf('function ghRepoField'))
  assert.ok(field.indexOf('if (ghLoading)') < field.indexOf('GitHub isn’t connected yet'))
})
