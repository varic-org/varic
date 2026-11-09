// The desktop landing chat's send, RUN against a fake shell and local backend: the list never
// waits for the send, a chat deleted on the web goes in one local write however many calls it
// spans, and nothing one chat does stops the rest going.
//
// Run: node --test apps/frontend/test/chat_cloud_flush.test.mjs
import { beforeEach, test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { load } from '../test-support/hook_runtime.mjs'

const calls = []
let unsynced = []
let answer = () => ({ ok: true, data: { id: 'h', synced: [] } })
const devtoolsService = {
  listUnsyncedChats: async () => unsynced,
  markChatSynced: async (ws, id, body) => { calls.push(['mark', id, body]) },
  deleteConversation: async (id) => { calls.push(['delete', id]) },
}
const listeners = new Map()
globalThis.window = {
  varic: {
    cloudRead: async () => ({ signedIn: true, rows: [] }),
    cloudProjectWrite: async (req) => { calls.push(['write', req.action, req.body?.client_id ?? req.cloud_id]); return answer(req) },
  },
  addEventListener: (k, fn) => listeners.set(k, fn),
  removeEventListener: k => listeners.delete(k),
  dispatchEvent: e => { listeners.get(e.type)?.() },
}
const flushed = () => new Promise(resolve => listeners.set('varic:chats-flushed', resolve))
const H = await load(fileURLToPath(new URL('../src/pages/DevToolsPage/ChatTab/useCloudSync.ts', import.meta.url)), {
  '../../../services': { devtoolsService },
})

const C1 = '11111111-1111-4111-8111-111111111111'
const msg = i => ({ client_id: `m${i}`, role: 'user', content: 'hi', model: '', created_at: `2026-10-19T10:${String(i % 60).padStart(2, '0')}:00Z`, attachments: [] })
const chat = (id, n, extra = {}) => ({ id, client_id: `c-${id}`, cloud_workspace_id: 7, title: null, pinned: null, cloud_id: null,
  pending_delete: false, too_big: false, messages: Array.from({ length: n }, (_, i) => msg(i)), ...extra })

beforeEach(() => { calls.length = 0; answer = () => ({ ok: true, data: { id: 'h', synced: [] } }) })

test('the list renders from this computer at once; the send runs behind it', async () => {
  let release
  answer = () => new Promise(r => { release = () => r({ ok: true, data: { id: 'h', synced: [] } }) })
  unsynced = [chat('a', 1)]
  const done = flushed()
  const rows = await H.syncedList(1, async () => [{ id: 'a', unsynced: true }])
  assert.deepEqual(rows.map(r => r.id), ['a'], 'listed while the hosted write is still out')
  assert.deepEqual(calls, [['write', 'chat-sync', 'c-a']])
  release()
  await done  // a send that landed something lists again
  assert.deepEqual(calls.map(c => c[0]), ['write', 'mark'])
})

test('a chat deleted on the web spanning two calls is dropped once, and the next chat still goes', async () => {
  unsynced = [chat('gone', 150, { cloud_id: C1 }), chat('next', 1, { messages: [{ ...msg(0), created_at: '2026-10-19T11:00:00Z' }] })]
  answer = req => req.body?.client_id === 'c-gone' ? { ok: false, status: 410, error: 'deleted' } : { ok: true, data: { id: 'h', synced: ['m0'] } }
  const done = flushed()
  await H.syncedList(2, async () => [])
  await done
  assert.deepEqual(calls, [
    ['write', 'chat-sync', 'c-gone'],
    ['mark', 'gone', { deleted: true }],  // one local write: never a delete that queues one for hosted
    ['write', 'chat-sync', 'c-next'],
    ['mark', 'next', { cloud_id: 'h', client_ids: ['m0'], title: undefined, pinned: undefined }],
  ])
})

test('a local drop that fails does not stop the send', async () => {
  devtoolsService.markChatSynced = async (ws, id, body) => { calls.push(['mark', id, body]); if (body.deleted) throw new Error('404') }
  unsynced = [chat('gone', 1, { cloud_id: C1 }), chat('next', 1, { messages: [{ ...msg(0), created_at: '2026-10-19T11:00:00Z' }] })]
  answer = req => req.body?.client_id === 'c-gone' ? { ok: false, status: 410, error: 'deleted' } : { ok: true, data: { id: 'h', synced: ['m0'] } }
  const done = flushed()
  await H.syncedList(3, async () => [])
  await done
  assert.deepEqual(calls.map(c => c.slice(0, 2)), [['write', 'chat-sync'], ['mark', 'gone'], ['write', 'chat-sync'], ['mark', 'next']])
})
