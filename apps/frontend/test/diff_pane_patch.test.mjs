// The Changes view draws a GitHub per-file `patch`, which has no file header.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const { transformSync } = require('esbuild')
const { parseDiff } = require('react-diff-view')
const read = path => readFileSync(new URL(`../../../packages/ui/src/components/${path}`, import.meta.url), 'utf8')
const { code } = transformSync(read('filePatch.ts'), { loader: 'ts', format: 'esm' })
const { withFileHeader } = await import(`data:text/javascript,${encodeURIComponent(code)}`)

const HUNK = '@@ -56,3 +56,5 @@ export const Login = () => {\n   />\n-  <B>Login</B>\n+  <B h="100px">\n+    Login\n+  </B>\n </V>'
const kinds = patch => {
  const [file] = parseDiff(withFileHeader(patch))
  const changes = file.hunks.flatMap(h => h.changes)
  return [file.type, changes.filter(c => c.type === 'insert').length, changes.filter(c => c.type === 'delete').length]
}

test('a GitHub patch shows its lines', () => {
  assert.throws(() => parseDiff(HUNK))
  assert.deepEqual(kinds(HUNK), ['modify', 3, 1])
})

test('a new file and a deleted file show as that', () => {
  assert.deepEqual(kinds('@@ -0,0 +1,2 @@\n+a\n+b'), ['add', 2, 0])
  assert.deepEqual(kinds('@@ -1,2 +0,0 @@\n-a\n-b'), ['delete', 0, 2])
})

test('every hunk, a missing last newline and a cut patch still show', () => {
  assert.deepEqual(kinds('@@ -1 +1 @@\n-a\n+b\n@@ -9 +9 @@\n-c\n+d\n\\ No newline at end of file'), ['modify', 2, 2])
  assert.deepEqual(kinds('@@ -1 +1,9 @@\n-a\n+b\n+c\n… diff truncated — open it on GitHub to see the rest.'), ['modify', 2, 1])
})

test('a git diff, which has its header, is passed through', () => {
  const full = `diff --git a/x b/x\n--- a/x\n+++ b/x\n${HUNK}`
  assert.equal(withFileHeader(full), full)
})

test('the pane parses through it', () => {
  assert.match(read('DiffPane.tsx'), /parseDiff\(withFileHeader\(patch\)\)/)
})
