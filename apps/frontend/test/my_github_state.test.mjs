// A GitHub token saved with no repo in the workspace to prove it on is kept as not checked
// (R630): the card says so rather than reading as checked. Source assertions.
//
// Run: npm test -w apps/frontend
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const card = readFileSync(join(here, '../src/pages/DevToolsPage/WorkspaceSettings/MyGitHub.tsx'), 'utf8')

test('the card reads the served state and says a token is not checked', () => {
  assert.match(card, /setUnchecked\(r\.state === 'unchecked'\)/)
  assert.match(card, /connected && unchecked \? `\$\{MY_GITHUB_HINT\} · \$\{NOT_CHECKED\}`/)
  assert.match(card, /NOT_CHECKED = 'Not checked yet/)
})

test('a save and a remove show their answer the same way a read does', () => {
  assert.match(card, /try \{ show\(await call\(\)\)/)
})
