// Stop means the AI stops -- however soon it is pressed, and the chat keeps that it was.
//
// Stop ignored a press for the first 600 ms of a reply (an arming timer), so a quick Stop
// did nothing and the reply ran on. Now it works the moment it shows; only the second click
// of a double-click on Send (which lands on Stop, drawn where Send was) is not a stop.
// Reopened, a stopped question reads "Stopped" again: the row's `stopped` becomes the same
// empty reply with a stopped trace that Stop left on screen.
//
// SOURCE-TEXT assertions: this app has no component runner (rulebook: vitest is
// apps/extension only), and messages.ts imports the plan/review helpers.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const CHAT = join(dirname(fileURLToPath(import.meta.url)), '../src/pages/DevToolsPage/ChatTab')
const read = (rel) => readFileSync(join(CHAT, rel), 'utf8')

test('a send arms Stop at once: no timer stands between Send and a working Stop', () => {
  const send = read('sendPipeline.ts')
  assert.doesNotMatch(send, /stopReadyTimerRef|setTimeout\(\(\) => \{ stopReadyRef/)
  assert.match(send, /stopReadyRef\.current = true\s+setStopReady\(true\)/)
  for (const f of ['chatState.ts', 'lifecycle.ts', 'conversationActions.ts', 'index.tsx']) {
    assert.doesNotMatch(read(f), /stopReadyTimerRef/, `${f} still holds the arming timer`)
  }
})

test('only the second click of a double-click is not a stop', () => {
  assert.match(read('conversationActions.ts'),
    /const handleStop = \(e: \{ detail: number \}\) => \{\s+if \(e\.detail > 1 \|\| !stopReadyRef\.current\) return/)
})

test('a stored stopped question reopens with the reply that reads Stopped', () => {
  assert.match(read('messages.ts'),
    /m\.stopped \? \[msg, \{ role: 'assistant', content: '', trace: \{ events: \[\], stopped: true \} \}\] : \[msg\]/)
  const open = read('conversationActions.ts')
  assert.match(open, /loaded\.push\(\.\.\.toClientMessages\(m\)\)/)
  assert.match(open, /read\.flatMap\(toClientMessages\)/)
})
