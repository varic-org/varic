// Run: node --test apps/frontend/test/chat_pick_kept.test.mjs
// Found by the owner 2026-12-06: a model picked in AI Chat was lost on a tab switch and on a
// restart. The person's pick is kept on this computer, per project (or per workspace for the
// workspace's chat), and a new chat starts on it.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { load, mount } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

const mem = new Map()
globalThis.window = { localStorage: {
  getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => { mem.set(k, String(v)) }, removeItem: k => { mem.delete(k) },
} }
const S = await loadTs('../src/pages/DevToolsPage/ChatTab/pickStore.ts')
const src = f => readFileSync(new URL(`../src/pages/DevToolsPage/ChatTab/${f}`, import.meta.url), 'utf8')

test('a pick is kept per project, and per workspace for the workspace chat', () => {
  assert.equal(S.pickScope(7, 1), 'p7')
  assert.equal(S.pickScope(null, 1), 'w1')
  S.writePick('w1', 'openrouter/openai/gpt-4o-mini')
  S.writePick('p7', 'claude-sonnet-5')
  assert.equal(S.readPick('w1'), 'openrouter/openai/gpt-4o-mini')
  assert.equal(S.readPick('p7'), 'claude-sonnet-5')
  assert.equal(S.readPick('p8'), '', 'another project has no pick of its own')
})

test('the default the person chose is kept as their choice; junk or unavailable storage reads as nothing kept', () => {
  S.writePick('w1', '')
  assert.equal(S.readPick('w1'), '')
  assert.equal(S.keptPick('w1'), '', 'chosen: not the same as never having picked')
  assert.equal(S.keptPick('p8'), null)
  mem.set('varic.chat.pick.w2', 'two words')
  assert.equal(S.readPick('w2'), '')
  assert.equal(S.keptPick('w2'), null)
  const real = globalThis.window.localStorage
  globalThis.window.localStorage = { getItem() { throw new Error('blocked') }, setItem() { throw new Error('blocked') }, removeItem() {} }
  assert.equal(S.readPick('w1'), '')
  assert.doesNotThrow(() => S.writePick('w1', 'x'))
  globalThis.window.localStorage = real
})

test('the composer keeps the person’s pick, a new chat starts on it, and a pick the chat drops by itself is not forgotten', () => {
  assert.match(src('chatState.ts'), /model: readPick\(scope\) \|\| PROJECT_DEFAULT_MODEL/)
  assert.match(src('chatState.ts'), /const pickModel = useCallback\(\(model: string\) => \{ writePick\(scope, model\); setSelectedModel\(model\) \}/)
  assert.match(src('index.tsx'), /setSelectedModel: pickModel, selectedEffort/)
  assert.match(src('index.tsx'), /setSelectedModel: startOnModel, setSelectedEffort/)
  // The automatic re-check (`modelState`) is handed the plain setter: it never writes the store.
  assert.match(src('index.tsx'), /selectedModel, setSelectedModel, catalog, connectedProviders, chatDefaultModel/)
  // The chat pane starts each scope through `useStartingPick`, told whose list it holds.
  assert.match(src('index.tsx'), /useStartingPick\(\{ conversations, listedHere: /)
})

// ── a restart: nothing kept, so the scope starts on what the person last used there ──────────

const CHAT = fileURLToPath(new URL('../src/pages/DevToolsPage/ChatTab/', import.meta.url))
const { useChatState, useStartingPick } = await load(`${CHAT}chatState.ts`, {
  '../../../components/ModelPicker': await loadTs('../src/components/ModelPicker/catalog.ts'),
})
const row = (id, model, at, more = {}) => ({ id, model, project_id: 7, pinned: false, mine: true, latest_activity: `2026-12-0${at}T00:00:00Z`, ...more })

/** The chat pane's pick (`useChatState`) started by `useStartingPick`, as ChatTab wires them.
 *  `open` again is the pane mounted again: the tab left and come back to, storage as it was. */
function open(props) {
  const p = { projectId: 7, workspaceId: 1, listedHere: true, ...props }
  const Probe = () => {
    const s = useChatState({ projectId: p.projectId, workspaceId: p.workspaceId, seedConversationId: null, chatSetInputRef: { current: null } })
    useStartingPick({ ...p, selectedModel: s.selectedModel, conversationId: s.conversationId, pickModel: s.pickModel })
    return s
  }
  const h = mount(Probe)
  return { get s() { return h.tree }, flush: () => h.flush(), show(next) { Object.assign(p, next); h.tree.forceRender(n => n + 1); h.flush() } }
}

test('with nothing kept (a restart), the chat starts on the model the person’s own newest chat here ran on', () => {
  mem.clear()
  const conversations = [ // as the list is ordered: pinned first, then newest
    row('old-pinned', 'old/pinned', 1, { pinned: true }),
    row('teammates', 'team/mates', 5, { mine: false }),
    row('elsewhere', 'other/project', 4, { project_id: 8 }),
    row('newest', 'mine/newest', 3),
    row('older', 'mine/older', 2),
  ]
  const c = open({ conversations })
  assert.equal(c.s.selectedModel, 'mine/newest')
  assert.equal(S.readPick('p7'), 'mine/newest', 'and the next new chat starts on it too')
})

test('the newest chat followed the default: nothing older is put in its place', () => {
  mem.clear()
  const c = open({ conversations: [row('newest', '', 3), row('older', 'mine/older', 2)] })
  assert.equal(c.s.selectedModel, '')
  assert.equal(S.keptPick('p7'), null)
})

test('"Project default", once chosen, is not overruled by leaving the tab or visiting another project', () => {
  mem.clear()
  const mine = [row('a', 'mine/newest', 3)]
  const c = open({ conversations: mine })
  c.s.pickModel(''); c.flush()
  assert.equal(c.s.selectedModel, '')
  assert.equal(open({ conversations: mine }).s.selectedModel, '', 'the tab left and come back to')
  const d = open({ conversations: mine })
  d.show({ projectId: 8, conversations: [row('b', 'other/project', 4, { project_id: 8 })] })
  assert.equal(d.s.selectedModel, 'other/project', 'the other project starts on its own')
  d.show({ projectId: 7, conversations: mine })
  assert.equal(d.s.selectedModel, '', 'and back here the choice stands')
  assert.equal(S.keptPick('p7'), '')
})

test('a list still holding another scope’s chats starts nothing; this scope’s own does', () => {
  mem.clear()
  const theirs = [row('w', 'other/workspace', 4, { project_id: null })]
  const c = open({ projectId: null, workspaceId: 2, conversations: theirs, listedHere: false })
  assert.equal(c.s.selectedModel, '')
  assert.equal(S.keptPick('w2'), null)
  c.show({ conversations: [row('x', 'this/workspace', 2, { project_id: null })], listedHere: true })
  assert.equal(c.s.selectedModel, 'this/workspace')
})

test('with a chat already open, the model is kept for the next new chat and the open one keeps its own', () => {
  mem.clear()
  const c = open({ conversations: [] })
  c.s.setConversationId('a'); c.s.startOnModel('open/chat'); c.flush()
  c.show({ conversations: [row('a', 'mine/newest', 3)] })
  assert.equal(c.s.selectedModel, 'open/chat')
  assert.equal(S.readPick('p7'), 'mine/newest')
})
