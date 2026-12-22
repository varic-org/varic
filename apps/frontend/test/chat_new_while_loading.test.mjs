// New chat pressed while a conversation is still being read stays blank: the read that lands
// late belongs to the chat just left.
//
// Run: node --test apps/frontend/test/chat_new_while_loading.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { load, mount } from '../test-support/hook_runtime.mjs'

const FILE = fileURLToPath(new URL('../src/pages/DevToolsPage/ChatTab/conversationActions.ts', import.meta.url))

test('a conversation that lands after New chat fills nothing', async () => {
  let land
  const set = []
  const answer = { compaction_log: [], messages: [], total_input_tokens: 9, total_output_tokens: 9, total_tokens_used: 18, total_cost_usd: 0 }
  const { useConversationActions } = await load(FILE, {
    '../../../services': { devtoolsService: { getConversationMessages: () => new Promise(r => { land = () => r(answer) }) } },
  })
  const noop = () => {}
  const args = new Proxy({ conversations: [], conversationId: null, newChatToken: 0, openConversationId: null,
    getBuffer: () => undefined, provisionalKeyRef: { current: null }, stopReadyRef: { current: null }, scope: { workspaceId: 4 },
    setConvStats: v => { if (typeof v !== 'function') set.push(v.tokens) } }, { get: (t, k) => (k in t ? t[k] : noop) })
  const h = mount(() => useConversationActions(args))
  h.tree.loadConversation('a')
  h.tree.handleNewChat()
  land()
  await h.settle()
  assert.deepEqual(set, [0], 'only New chat’s own reset')
  h.tree.loadConversation('a')
  land()
  await h.settle()
  assert.deepEqual(set, [0, 18], 'opened and waited for, it fills')
})

test('a conversation that lands after its scope was left fills nothing, even back in it', async () => {
  const lands = []
  const shown = []
  const { useConversationActions } = await load(FILE, {
    '../../../services': { devtoolsService: { getConversationMessages: id => new Promise(r => lands.push(() => r({ compaction_log: [], messages: [], total_tokens_used: id }))) } },
    '../../../services/devtoolsService': { scopeKey: scope => `w${scope.workspaceId}` },
  })
  const props = { conversations: [], conversationId: null, newChatToken: 0, openConversationId: null,
    getBuffer: () => undefined, provisionalKeyRef: { current: null }, stopReadyRef: { current: null }, scope: { workspaceId: 4 },
    setConvStats: v => { if (typeof v !== 'function') shown.push(v.tokens) } }
  const args = new Proxy(props, { get: (t, k) => (k in t ? t[k] : () => {}) })
  const h = mount(() => useConversationActions(args))
  h.tree.loadConversation('a')
  for (const workspaceId of [5, 4]) { props.scope = { workspaceId }; h.render(); await h.settle() }
  lands[0]()
  await h.settle()
  assert.deepEqual(shown, [])
})
