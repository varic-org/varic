// No row in either plane has id 0, so a `projectId ?? 0` is a request for nowhere that looks
// like a request for somewhere: the workspace AI Chat's "connect a provider" saved to
// `/projects/0/…`, got a 404 and said the connect failed. A screen with no project passes
// null and the workspace; one that needs a project is not drawn without one.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { join, dirname, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

const SRC = join(dirname(fileURLToPath(import.meta.url)), '../src')
const files = (dir) => readdirSync(dir, { withFileTypes: true }).flatMap(e =>
  e.isDirectory() ? files(join(dir, e.name)) : /\.tsx?$/.test(e.name) ? [join(dir, e.name)] : [])

test('no project or workspace id falls back to 0, and no call names project 0', () => {
  const zero = /\b(projectId|project_id|workspaceId|workspace_id|pid|wid)\)?\s*(\?\?|\|\|)\s*0\b/
  const nowhere = /\/projects\/0\/|project_id=0\b|project_id:\s*0\b/
  const found = []
  for (const file of files(SRC)) {
    readFileSync(file, 'utf8').split('\n').forEach((line, i) => {
      if (/^\s*(\/\/|\*|\/\*)/.test(line)) return
      if (zero.test(line) || nowhere.test(line)) found.push(`${relative(SRC, file)}:${i + 1}: ${line.trim()}`)
    })
  }
  assert.deepEqual(found, [])
})

test('the workspace chat connects a provider to the WORKSPACE', () => {
  const models = readFileSync(join(SRC, 'pages/DevToolsPage/ChatTab/modelState.ts'), 'utf8')
  const call = models.slice(models.indexOf('useConnectProvider({'))
  assert.match(call, /^useConnectProvider\(\{\s*projectId,\s*workspaceId,/)
})
