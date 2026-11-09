// The desktop's landing chat runs on this computer and saves its text to the hosted workspace
// (Addendum W). The pure half (ChatTab/cloudSync.ts) is RUN here: what goes out and in what
// order, the merged sidebar, what an open imports. The wiring is source assertions — this app
// has no component runner.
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
const read = (rel) => readFileSync(join(here, rel), 'utf8')
const { transformSync } = createRequire(import.meta.url)('esbuild')
const file = join(mkdtempSync(join(tmpdir(), 'cloud-sync-')), 'cloudSync.mjs')
writeFileSync(file, transformSync(read('../src/pages/DevToolsPage/ChatTab/cloudSync.ts'), { loader: 'ts', format: 'esm' }).code)
const S = await import(file)

const C1 = '11111111-1111-4111-8111-111111111111'
const C2 = '22222222-2222-4222-8222-222222222222'
const m = (at, extra = {}) => ({ client_id: `${at}`, role: 'user', content: 'hi', model: '', created_at: at, attachments: [], ...extra })
const chat = (id, at, extra = {}) => ({ id, client_id: `c-${id}`, cloud_workspace_id: 7, title: id, pinned: false, cloud_id: null, pending_delete: false, messages: [m(at)], too_big: false, ...extra })

test('unsynced chats go out in time order; a pending delete with a hosted copy is a delete', () => {
  const out = S.outbox([
    chat('late', '2026-10-19T10:05:00Z'),
    chat('early', '2026-10-19T10:01:00Z', { messages: [m('2026-10-19T10:03:00Z'), m('2026-10-19T10:01:00Z')] }),
    chat('gone', '2026-10-19T10:00:00Z', { pending_delete: true, cloud_id: C1, messages: [] }),
    chat('never-saved', '2026-10-19T09:00:00Z', { pending_delete: true, messages: [] }),
  ])
  assert.deepEqual(out.map(o => [o.kind, o.id]), [['delete', 'gone'], ['sync', 'early'], ['sync', 'late']])
  const early = out[1]
  assert.deepEqual(early.body.messages.map(x => x.created_at), ['2026-10-19T10:01:00Z', '2026-10-19T10:03:00Z'], 'messages in time order')
  assert.deepEqual(Object.keys(early.body).sort(), ['client_id', 'messages', 'pinned', 'title'])
  assert.equal(out[0].cloudId, C1)
  assert.ok(out.every(o => o.workspaceId === 7), 'each goes to the workspace its chat was made under')
})

// Review: a rename or pin made on the web was undone by the next message from the desktop. The
// local backend nulls a title and pin hosted already holds; they are then left out of the body.
test('a title and pin hosted already holds are not sent again', () => {
  const [o] = S.outbox([chat('synced', '2026-10-19T10:00:00Z', { title: null, pinned: null, cloud_id: C1 })])
  assert.deepEqual(Object.keys(o.body).sort(), ['client_id', 'messages'])
  const [p] = S.outbox([chat('pinned', '2026-10-19T10:00:00Z', { title: null, pinned: true, cloud_id: C1 })])
  assert.deepEqual(Object.keys(p.body).sort(), ['client_id', 'messages', 'pinned'])
})

test('the sidebar: local chats, plus the hosted ones with no local copy, de-duplicated by cloud id', () => {
  const local = [{ id: 'L1', cloud_id: C1, title: 'mine', pinned: false, latest_activity: '2026-10-19T10:00:00Z' }, { id: 'L2', title: 'new', pinned: false, latest_activity: '2026-10-19T11:00:00Z' }]
  const hosted = [{ id: C1, title: 'mine', pinned: false, latest_activity: '2026-10-19T10:00:00Z' }, { id: C2, title: 'from the web', pinned: false, latest_activity: '2026-10-19T09:00:00Z' }]
  const rows = S.mergeRows(local, hosted)
  assert.deepEqual(rows.map(r => r.id), ['L1', 'L2', `cloud:${C2}`])
  assert.equal(rows[2].hosted_only, true)
  assert.equal(S.hostedId(`cloud:${C2}`), C2)
  assert.equal(S.hostedId('L1'), null)
  assert.deepEqual(S.mergeRows(local, null).map(r => r.id), ['L1', 'L2'], 'offline: hosted-only chats are not listed')
})

test('a hosted-only chat opens by importing it whole; a reopen imports everything, deduped by id', () => {
  const hosted = { id: C2, title: 'from the web', pinned: true }
  const messages = [
    { id: 'h1', role: 'user', content: 'a', timestamp: '2026-10-19T09:00:00Z', model_used: 'x', attachments: [{ name: 'f.txt', url: '/x' }] },
    { id: 'h2', role: 'assistant', content: 'b', timestamp: '2026-10-19T09:01:00Z', client_id: C1 },
  ]
  const body = S.importBody(hosted, messages)
  assert.deepEqual(body, {
    cloud_id: C2, title: 'from the web', pinned: true,
    messages: [
      { cloud_message_id: 'h1', client_id: null, role: 'user', content: 'a', model: 'x', created_at: '2026-10-19T09:00:00Z', attachments: [{ name: 'f.txt' }] },
      { cloud_message_id: 'h2', client_id: C1, role: 'assistant', content: 'b', model: '', created_at: '2026-10-19T09:01:00Z', attachments: [] },
    ],
  })
})

// Review 6: device B's offline messages reach hosted with their own (older) time, so a time
// filter on reopen dropped them. The import dedupes by id; nothing is filtered by time.
test('a reopen never filters by time: another device\'s older messages still come in', () => {
  assert.equal(S.newerThan, undefined)
  const actions = read('../src/pages/DevToolsPage/ChatTab/conversationActions.ts')
  assert.doesNotMatch(actions, /latest_activity/)
  assert.doesNotMatch(read('../src/pages/DevToolsPage/ChatTab/useCloudSync.ts'), /newerThan|latest/)
})

// Review 7: the shell refuses more than 200 messages or 1 MB a call, so one call per chat
// left a long chat unsynced for good. Chunks of the same chat, oldest first.
test('a long chat goes out in chunks: at most 100 messages and 512 KB a call', () => {
  const many = Array.from({ length: 250 }, (_, i) => m(`2026-10-19T10:00:${String(i % 60).padStart(2, '0')}.${String(i).padStart(3, '0')}Z`))
  const out = S.outbox([chat('long', '2026-10-19T10:00:00Z', { messages: many })])
  assert.deepEqual(out.map(o => [o.kind, o.id, o.body.messages.length]), [['sync', 'long', 100], ['sync', 'long', 100], ['sync', 'long', 50]])
  assert.ok(out.every(o => o.body.client_id === 'c-long' && o.body.title === 'long'))
  const big = 'x'.repeat(300 * 1024)
  const heavy = S.outbox([chat('heavy', '2026-10-19T10:00:00Z', { messages: [m('2026-10-19T10:00:01Z', { content: big }), m('2026-10-19T10:00:02Z', { content: big }), m('2026-10-19T10:00:03Z')] })])
  assert.deepEqual(heavy.map(o => o.body.messages.length), [1, 2])
  for (const o of heavy) assert.ok(new TextEncoder().encode(JSON.stringify(o.body)).length <= 512 * 1024 + 1024)
  assert.deepEqual(S.outbox([chat('empty', '2026-10-19T10:00:00Z', { messages: [] })]).map(o => o.body.messages.length), [0], 'a chat with no new messages still sends its title')
})

// PR #931 review: the cap lived in three places with three values, and one message over it
// wedged the chat's whole sync. One number; the local backend keeps a message over it out of the
// outbox and says so once (`too_big`), and the page sends the rest.
test('one size cap on all three planes; a chat with a message over it says so, the rest go', () => {
  const shell = createRequire(import.meta.url)('../../desktop/lib/cloudchat.js')
  assert.equal(S.MAX_SYNC_BYTES, 1_000_000)
  assert.equal(shell.MAX_BYTES, S.MAX_SYNC_BYTES)
  const out = S.outbox([chat('log', '2026-10-19T10:00:00Z', { too_big: true, messages: [m('2026-10-19T10:00:01Z'), m('2026-10-19T10:00:03Z')] })])
  assert.deepEqual(out.map(o => o.kind), ['sync', 'too-big'])
  assert.deepEqual(out[0].body.messages.map(x => x.created_at), ['2026-10-19T10:00:01Z', '2026-10-19T10:00:03Z'])
  assert.equal(out[1].error, S.TOO_BIG)
  const edge = m('2026-10-19T10:00:04Z', { content: 'x'.repeat(S.MAX_SYNC_BYTES - 400) })
  const [fits, ...none] = S.outbox([chat('edge', '2026-10-19T10:00:00Z', { messages: [edge] })])
  assert.deepEqual([fits.kind, fits.body.messages.length, none], ['sync', 1, []], 'just under the cap still goes')
})

// PR #931 re-review: a synced chat whose only owed message was too big sent an EMPTY hosted
// sync on every refresh, forever. Nothing to carry is no call.
test('a chat with nothing to carry sends no sync: only the too-big note', () => {
  const held = chat('log', '2026-10-19T10:00:00Z', { title: null, pinned: null, cloud_id: C1, too_big: true, messages: [] })
  assert.deepEqual(S.outbox([held]).map(o => o.kind), ['too-big'])
  assert.deepEqual(S.outbox([{ ...held, too_big: false }]), [])
  const renamed = S.outbox([{ ...held, title: 'Logs', too_big: false }])
  assert.deepEqual(renamed.map(o => [o.kind, o.body.title, o.body.messages.length]), [['sync', 'Logs', 0]], 'a rename alone still goes')
})

// PR #931 review: a chat its author deleted on the web 404'd every sync from the desktop for
// good. Hosted says 410; the copy here goes too, without a delete hosted would refuse.
test('a sync of a chat deleted on hosted is gone, and the copy here is dropped', () => {
  const syn = { kind: 'sync', id: 'x', body: {} }
  assert.equal(S.settle(syn, { ok: false, status: 410, error: 'deleted' }), 'gone')
  assert.equal(S.settle({ kind: 'delete', id: 'x', cloudId: C1 }, { ok: false, status: 410, error: 'x' }), 'failed')
  // The drop itself is RUN in chat_cloud_flush.test.mjs. The ack carries the head it sent, so a
  // rename made mid-flight is not marked held.
  const hook = read('../src/pages/DevToolsPage/ChatTab/useCloudSync.ts')
  assert.match(hook, /client_ids: res\.data\.synced, title: o\.body\.title, pinned: o\.body\.pinned/)
})

// Review 7 + 10: what one answer means. A delete the server no longer has (404) is done; the
// server unanswered is offline; a 5xx is tried again quietly; any other refusal is shown.
test('each answer is settled: done, offline, retry, or a failure the chat shows', () => {
  const del = { kind: 'delete', id: 'x', cloudId: C1 }
  const syn = { kind: 'sync', id: 'x', body: {} }
  assert.equal(S.settle(del, { ok: true }), 'done')
  assert.equal(S.settle(del, { ok: false, status: 404, error: 'Not found' }), 'done')
  assert.equal(S.settle(syn, { ok: false, status: 404, error: 'Not found' }), 'failed')
  assert.equal(S.settle(syn, { ok: false, error: 'Your Varic server could not be reached.' }), 'offline')
  assert.equal(S.settle(syn, { ok: false, status: 502, error: 'x' }), 'retry')
  assert.equal(S.settle(syn, { ok: false, status: 400, error: 'At most 200 messages a sync.' }), 'failed')
  assert.equal(S.settle(syn, { ok: false, error: 'That is not a change the app can make on your Varic server.' }), 'failed')
  assert.equal(S.marker({ unsynced: true }, true, 'At most 200 messages a sync.'), 'Couldn’t save to your Varic server: At most 200 messages a sync.')
  assert.equal(S.marker({ unsynced: true }, false, 'x'), 'Couldn’t save to your Varic server: x', 'a failure outranks the offline line')
})

// Review 5: a teammate's shared chat is read and copied, never continued — on the desktop too.
test('a teammate\'s shared chat is listed as theirs, and a local fork of one is cleared', () => {
  const local = [{ id: 'L1', cloud_id: C1, title: 'fork', pinned: false }, { id: 'L2', cloud_id: C2, title: 'mine', pinned: false }]
  const hosted = [{ id: C1, title: 'theirs', pinned: false, mine: false, author: 'Bo' }, { id: C2, title: 'mine', pinned: false, mine: true }]
  const rows = S.mergeRows(local, hosted)
  assert.deepEqual(rows.map(r => r.id), ['L2', `cloud:${C1}`], 'the fork is hidden, the shared chat is listed from hosted')
  assert.equal(rows[1].mine, false)
  assert.deepEqual(S.forks(local, hosted), ['L1'])
  assert.deepEqual(S.forks(local, null), [])
})

test('the wiring: a shared chat opens read-only from hosted, copies through the shell, and forks are deleted', () => {
  const actions = read('../src/pages/DevToolsPage/ChatTab/conversationActions.ts')
  assert.match(actions, /conv\?\.mine === false/)
  assert.match(actions, /readHosted\(cloudId\)/)
  const hook = read('../src/pages/DevToolsPage/ChatTab/useCloudSync.ts')
  assert.match(hook, /forks\(rows, /)
  assert.match(hook, /action: 'chat-copy'/)
  assert.match(hook, /action: 'chat-sync', workspace_id: o\.workspaceId/)
  assert.match(hook, /action: 'chat-delete', workspace_id: o\.workspaceId/)
  assert.match(read('../src/pages/DevToolsPage/ChatTab/index.tsx'), /copyHosted\(/)
})

test('offline: nothing is sent, and an unsynced chat says it is saved here', () => {
  assert.equal(S.marker({ unsynced: true }, false), 'Saved on this computer — syncs when you’re online')
  assert.equal(S.marker({ unsynced: true }, true, ''), '')
  assert.equal(S.marker({ unsynced: true }, true), '')
  assert.equal(S.marker({ unsynced: false }, false), '')
  const src = read('../src/pages/DevToolsPage/ChatTab/useCloudSync.ts')
  assert.match(src, /if \(!b\?\.cloudProjectWrite \|\| !online\(\)\) return null/)
})

test('the web never calls the bridge: no window.varic, no sync and no merge', () => {
  assert.equal(S.canSync(undefined), false)
  assert.equal(S.canSync({ cloudRead: () => {} }), false)
  assert.equal(S.canSync({ cloudRead: () => {}, cloudProjectWrite: () => {} }), true)
  const src = read('../src/pages/DevToolsPage/ChatTab/useCloudSync.ts')
  assert.match(src, /canSync\(window\.varic\)/)
})

test('the wiring: the sidebar merges, an open imports, a share goes to the hosted copy', () => {
  assert.match(read('../src/pages/DevToolsPage/roomConversations.ts'), /isWorkspaceScope\(scope\) \? syncedList\(scope\.workspaceId, list\) : list\(\)/)
  assert.match(read('../src/pages/DevToolsPage/ChatTab/useCloudSync.ts'), /mergeRows\(rows, /)
  assert.match(read('../src/pages/DevToolsPage/ChatTab/conversationActions.ts'), /hostedId\(id\)/)
  const sidebar = read('../src/pages/DevToolsPage/ChatTab/ConversationSidebar.tsx')
  assert.match(sidebar, /shareChat\(conv, workspaceId, !shared\)/)
  assert.match(read('../src/pages/DevToolsPage/ChatTab/cloudSync.ts'), /Files stay on/)
})

test('the landing chat says once where its text is saved', () => {
  const src = read('../src/pages/DevToolsPage/ChatTab/EmptyState.tsx')
  assert.match(src, /Chats save to \$\{account\.workspace\}, private to you\./)
  assert.match(src, /onWorkspace && canSync\(window\.varic\)/)
})

// Seen in the verify instance: the local outbox route failing (an older backend) read as
// "offline" and hid the hosted chats. Only the server unanswered, or the OS, is offline.
test('a local error while sending is not offline: the hosted chats are still listed', () => {
  const src = read('../src/pages/DevToolsPage/ChatTab/useCloudSync.ts')
  assert.match(src, /\.catch\(\(\) => \(online\(\) \? \{ failed: new Map<string, string>\(\), moved: false \} : null\)\)/)
})

// Seen in the verify instance: the person's own chat from the web read "by a teammate".
test('a hosted-only chat of one\'s own is not labelled a teammate\'s', () => {
  const src = read('../src/pages/DevToolsPage/ChatTab/ConversationSidebar.tsx')
  assert.match(src, /\{conv\.mine === false && \(\n\s*<Text[^>]*>by \{conv\.author/)
})
