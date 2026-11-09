// Board -> chat re-opens the conversation that was on screen, never another room's (night3 A).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const src = readFileSync(join(here, '../src/pages/DevToolsPage/reopenOnChat.ts'), 'utf8')
const js = transformSync(src, { loader: 'ts', format: 'esm' }).code
const { conversationToReopen } = await import('data:text/javascript;base64,' + Buffer.from(js).toString('base64'))

test('board to chat re-opens the live conversation', () => {
  assert.equal(conversationToReopen('board', 'chat', null, 'c1'), 'c1')
})

test('a room switch cleared the binding: nothing to re-open', () => {
  assert.equal(conversationToReopen('board', 'chat', null, null), null)
})

test('provisional keys, explicit ?conv and other transitions re-open nothing', () => {
  assert.equal(conversationToReopen('board', 'chat', null, 'new:1'), null)
  assert.equal(conversationToReopen('board', 'chat', 'c2', 'c1'), null)
  assert.equal(conversationToReopen('chat', 'chat', null, 'c1'), null)
})
