// Run: node --test apps/frontend/test/chat_pick_returns.test.mjs
// Found by a desktop end-to-end test 2026-12-06: after an app restart the chat could read
// "Choose a model" instead of its conversation's model. The page had read what is connected
// before the app handed the team's pass to its backend, dropped the pick as not runnable, and
// nothing brought it back when the same read then said connected.
//
// A pick the chat drops by itself is set aside and comes back when it can run again; nothing is
// dropped while the team's keys are not known yet; any choice made since wins.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { load, mount } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

const mem = new Map()
globalThis.window = { localStorage: {
  getItem: k => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => { mem.set(k, String(v)) }, removeItem: k => { mem.delete(k) },
} }
const CHAT = fileURLToPath(new URL('../src/pages/DevToolsPage/ChatTab/', import.meta.url))
const CATALOG = await loadTs('../src/components/ModelPicker/catalog.ts')
const TEAMS = { id: 'gw/m', name: 'M', provider: 'gw', runtime: 'r', capabilities: [] }
const MINE = { id: 'own/m', name: 'O', provider: 'own', runtime: 'r', capabilities: [] }
const TEAM = { id: 1, name: 'test' }

/** The chat's own pick state (`useChatState`) under its model re-check (`useChatModels`), with
 *  the server's answers in `env`: change them and call `again()` (a cloud-changed re-read). */
async function chat({ projectId = null, app = false, sources = {}, team = TEAM, held = [], defaultModel = '' } = {}) {
  mem.clear()
  const env = { app, sources, team, held, epoch: 0, projectId, gate: null }
  const of = (answer, pid) => (typeof answer === 'function' ? answer(pid) : answer)
  const { useChatState } = await load(`${CHAT}chatState.ts`, { '../../../components/ModelPicker': CATALOG })
  const { useChatModels } = await load(`${CHAT}modelState.ts`, {
    '../../../services': { devtoolsService: { thisComputer: async () => ({ team: { online: true } }),
      listHarnesses: async pid => ({ models: [TEAMS, MINE], key_sources: of(env.sources, pid), chat_runtimes: ['r'], team_workspace: env.team,
        chat_default_model: defaultModel }) } },
    '../../../services/teamService': { hasTeamBridge: () => env.app },
    '../../../components/ConnectProvider/held': { heldProviders: async pid => { await env.gate; return of(env.held, pid) }, teamServerHeld: async () => false },
    '../../../components/ConnectProvider': { useConnectProvider: () => ({}) },
    '../../../components/ModelPicker': CATALOG,
    '../../../components/modelCatalog': { toCatalogModels: rows => rows },
    '../../../utils/keyLookup': await loadTs('../src/utils/keyLookup.ts'),
    '../../../hooks/useCloudEpoch': { useCloudEpoch: () => env.epoch },
  })
  const Probe = () => {
    const s = useChatState({ projectId: env.projectId, workspaceId: 4, seedConversationId: null, chatSetInputRef: { current: null } })
    useChatModels({ ...s, projectId: env.projectId, workspaceId: 4 })
    return s
  }
  const h = mount(Probe)
  await h.settle()
  return { env, get s() { return h.tree }, settle: () => h.settle(),
    again: async () => { env.epoch += 1; h.tree.forceRender(n => n + 1); await h.settle() },
    /** The pane shows another scope without remounting (project -> the workspace's chat). */
    go: async pid => { env.projectId = pid; h.tree.forceRender(n => n + 1); await h.settle() } }
}

test('the app has not handed the team’s pass over yet: the conversation’s model is not dropped, and stands when it arrives', async () => {
  const c = await chat({ app: true, sources: {}, team: null })
  c.s.startOnModel('gw/m') // the conversation opened at start
  await c.settle()
  assert.equal(c.s.selectedModel, 'gw/m', 'the team’s keys are not known yet: nothing is judged')
  Object.assign(c.env, { sources: { gw: 'team' }, team: TEAM })
  await c.again()
  assert.equal(c.s.selectedModel, 'gw/m')
})

test('with the team known, a model whose provider nobody holds is dropped -- in the app and on the web', async () => {
  for (const app of [true, false]) {
    const c = await chat({ app, projectId: 3, sources: { own: 'workspace' }, held: ['own'] })
    c.s.startOnModel('gw/m')
    await c.settle()
    assert.equal(c.s.selectedModel, '', `app: ${app}`)
  }
})

test('a pick dropped because its provider was not connected comes back when it is, in the same chat', async () => {
  const c = await chat({ projectId: 3 })
  c.s.pickModel('gw/m')
  await c.settle()
  assert.equal(c.s.selectedModel, '', 'not connected: the default, not a model selected and disabled')
  c.env.held = ['gw']
  await c.again()
  assert.equal(c.s.selectedModel, 'gw/m', 'connected again: the pick is back')
  // The team's key connecting it counts the same.
  const t = await chat({ projectId: 3 })
  t.s.startOnModel('gw/m')
  await t.settle()
  t.env.sources = { gw: 'team' }
  await t.again()
  assert.equal(t.s.selectedModel, 'gw/m')
})

test('a choice made after the drop wins: the default the person chose, or another chat’s model', async () => {
  const c = await chat({ projectId: 3, held: ['own'] })
  c.s.pickModel('gw/m')
  await c.settle()
  c.s.pickModel('') // the person chooses the project default themselves
  await c.settle()
  c.env.held = ['own', 'gw']
  await c.again()
  assert.equal(c.s.selectedModel, '', 'never overruled')

  const o = await chat({ projectId: 3, held: ['own'] })
  o.s.startOnModel('gw/m')
  await o.settle()
  o.s.startOnModel('own/m') // another conversation opened
  await o.settle()
  o.env.held = ['own', 'gw']
  await o.again()
  assert.equal(o.s.selectedModel, 'own/m')
})

test('a workspace chat: the dropped pick comes back ahead of the harness’s model, which opens it meanwhile only if it can run', async () => {
  const c = await chat({ defaultModel: 'own/m' })
  c.s.startOnModel('gw/m')
  await c.settle()
  assert.equal(c.s.selectedModel, '', 'neither can run: the picker asks')
  c.env.held = ['own', 'gw']
  await c.again()
  assert.equal(c.s.selectedModel, 'gw/m', 'the conversation’s own model, not the harness’s')
})

test('a conversation opened before its row was read shows its model once the row arrives', async () => {
  const picks = []
  const noop = () => {}
  const { useConversationActions } = await load(`${CHAT}conversationActions.ts`, {
    '../../../services': { devtoolsService: { getConversationMessages: () => new Promise(() => {}) }, isWorkspaceScope: () => false },
    '../../../services/devtoolsService': { isWorkspaceScope: () => false },
    './cloudSync': { hostedId: () => null }, './useCloudSync': {},
  })
  const props = { scope: { projectId: 3 }, streamId: null, readOnly: false, conversations: [], conversationId: null,
    openConversationId: 'c1', onOpenConversationConsumed: noop, getBuffer: noop, rePin: noop, provisionalKeyRef: { current: null },
    setConversationId: id => { props.conversationId = id }, setMessages: noop, setMessagesLoading: noop, setLoadError: noop, setConvStats: noop,
    setSelectedModel: m => picks.push(m), newChatToken: 0, openFreshChat: false }
  const { useChatState } = await load(`${CHAT}chatState.ts`, { '../../../components/ModelPicker': CATALOG })
  const Probe = () => { const s = useChatState({ projectId: 3, seedConversationId: null, chatSetInputRef: { current: null } }); useConversationActions(props); return s }
  const h = mount(Probe)
  assert.deepEqual(picks, [], 'its row is not read yet: no model to show')
  props.conversations = [{ id: 'c0', model: 'own/m' }, { id: 'c1', model: 'gw/m' }]
  h.tree.forceRender(n => n + 1); h.flush()
  assert.deepEqual(picks, ['gw/m'])
  props.conversations = [...props.conversations]
  h.tree.forceRender(n => n + 1); h.flush()
  assert.deepEqual(picks, ['gw/m'], 'once: a model picked for it afterwards stays')
})

test('a scope’s kept pick is judged on its own connections, never the scope the pane showed before', async () => {
  // Project 3 holds `own` only; the workspace's chat holds `gw` too and keeps a pick on it.
  const held = pid => (pid === null ? ['own', 'gw'] : ['own'])
  const sources = pid => (pid === null ? { own: 'workspace', gw: 'workspace' } : { own: 'workspace' })
  const c = await chat({ projectId: 3, held, sources, defaultModel: 'own/m' })
  mem.set('varic.chat.pick.w4', 'gw/m')
  let landed
  c.env.gate = new Promise(resolve => { landed = resolve }) // what is connected answers last
  await c.go(null)
  assert.equal(c.s.selectedModel, 'gw/m', 'not dropped on the project’s answers, nor replaced by the harness’s model')
  landed(); await c.settle()
  assert.equal(c.s.selectedModel, 'gw/m')
  // And the other way: a pick this scope truly cannot run is still dropped once ITS answers land.
  mem.set('varic.chat.pick.p3', 'gw/m')
  await c.go(3)
  assert.equal(c.s.selectedModel, '')
})

test('nothing connected: a kept model whose server is gone does not stay selected (the composer then says nothing is connected)', async () => {
  const c = await chat({ held: [], sources: {} })
  c.s.startOnModel('endpoint/fake-model') // kept, or started from the scope's last chat
  await c.settle()
  assert.equal(c.s.selectedModel, '')
})
