// Enter pressed while a conversation's history is still loading is SENT when the load
// ends, never dropped. Opening an empty workstream chat showed an enabled Send for the
// ~400 ms its (empty) history took to arrive, and the first Enter in that gap did nothing:
// the text stayed in the box and a second Enter sent it. The button and the key now agree
// -- both accept the send, and it leaves once the history is there to seed it with.
//
// queuedSend.ts is a react-free leaf: it is transpiled and RUN. That sendPipeline routes
// handleSend through it is a SOURCE-TEXT assertion -- this app has no component runner
// (rulebook: vitest is apps/extension only).
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const CHAT = join(here, '../src/pages/DevToolsPage/ChatTab')
const read = (rel) => readFileSync(join(CHAT, rel), 'utf8')

const out = mkdtempSync(join(tmpdir(), 'queued-send-'))
const file = join(out, 'queuedSend.mjs')
writeFileSync(file, transformSync(read('queuedSend.ts'), { loader: 'ts', format: 'esm' }).code)
const { sendVerdict, releasesQueued } = await import(file)

test('a send while the history loads is queued, not dropped', () => {
  assert.equal(sendVerdict({ hasContent: true, loading: false, messagesLoading: true }), 'queue')
})

test('an ordinary send goes at once; nothing to send, or a turn in flight, does not', () => {
  assert.equal(sendVerdict({ hasContent: true, loading: false, messagesLoading: false }), 'send')
  assert.equal(sendVerdict({ hasContent: false, loading: false, messagesLoading: true }), 'drop')
  assert.equal(sendVerdict({ hasContent: true, loading: true, messagesLoading: false }), 'drop')
  assert.equal(sendVerdict({ hasContent: true, loading: true, messagesLoading: true }), 'drop')
})

test('the queued send leaves when the load ends, into the conversation it was pressed in', () => {
  assert.equal(releasesQueued({ conversationId: 'a' }, 'a', false), true)
  assert.equal(releasesQueued({ conversationId: null }, null, false), true)
  assert.equal(releasesQueued({ conversationId: 'a' }, 'a', true), false, 'still loading')
  assert.equal(releasesQueued({ conversationId: 'a' }, 'b', false), false,
    'the person opened another chat while it waited: the text must not land there')
  assert.equal(releasesQueued(null, 'a', false), false, 'nothing was queued')
})

test('handleSend asks the verdict, and an effect on the load releases the queue', () => {
  const src = read('sendPipeline.ts')
  assert.match(src, /sendVerdict\(/)
  assert.match(src, /releasesQueued\(/)
  assert.doesNotMatch(src, /\|\| loading \|\| messagesLoading\) return\n\s+\/\/ Phase 2a/,
    'handleSend still returns silently while the history loads')
})

// "New chat" in the chat's own sidebar is a CLAIM the room-entry seed can see. The seed
// opens the room's latest conversation once the list arrives; pressed before that, the
// sidebar's New chat reset only ChatTab's view, the seed then re-opened the latest chat,
// and the message typed into the "new" chat was sent into that one. The room bar's New
// chat already went through `requestNewChat` (the token the seed checks); now both do.
test("the sidebar's New chat goes through the claim the entry seed checks", () => {
  const PAGE = join(CHAT, '..')
  const page = (rel) => readFileSync(join(PAGE, rel), 'utf8')
  assert.match(page('index.tsx'), /newChatTokenRef\.current !== newChatClaim/,
    'the entry seed no longer checks the New chat claim')
  assert.match(page('panes.tsx'), /onNewChat=\{requestNewChat\}/)
  assert.match(read('shell.tsx'), /onNew=\{onNewChat \?\? handleNewChat\}/)
})
