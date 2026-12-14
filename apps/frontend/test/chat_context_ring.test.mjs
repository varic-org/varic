// Run: node --test apps/frontend/test/chat_context_ring.test.mjs
// AI Chat's context ring: how full the conversation's context is for the model it sends on,
// what a switch to another model would do to its history, and Compress now.
import { test, mock } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
import { all, load, mount, text, walk } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

globalThis.window ??= globalThis
const CHAT = fileURLToPath(new URL('../src/pages/DevToolsPage/ChatTab/', import.meta.url))
const M = await loadTs('../src/pages/DevToolsPage/ChatTab/contextMeter.ts')
const ctx = (over = {}) => ({ used: 108_000, window: 256_000, threshold: 240_000, model: 'kimi-k2.7-code',
  compressed: false, compressed_pending: false, can_compress: true, ...over })

test('numbers: exact under 1000, one decimal under 10k, whole k, then M', () => {
  assert.equal(M.fmtK(950), '950')
  assert.equal(M.fmtK(8400), '8.4k')
  assert.equal(M.fmtK(8000), '8k')
  assert.equal(M.fmtK(108_000), '108k')
  assert.equal(M.fmtK(256_000), '256k')
  assert.equal(M.fmtK(1_050_000), '1.05M')
  assert.equal(M.fmtK(999_900), '1M')
})

test('the ring’s state: hidden empty, normal, near, compressed, window unknown, full for a smaller model', () => {
  assert.equal(M.ringState(null), 'hidden')
  assert.equal(M.ringState(ctx({ used: 0 })), 'hidden')
  assert.equal(M.ringState(ctx()), 'normal')
  assert.equal(M.ringState(ctx({ used: 192_000 })), 'near', 'at 80% of where it compresses')
  assert.equal(M.ringState(ctx({ used: 191_999 })), 'normal')
  assert.equal(M.ringState(ctx({ compressed_pending: true })), 'pending')
  assert.equal(M.ringState(ctx({ window: null })), 'unknown')
  assert.equal(M.ringState(ctx(), 'compress'), 'full')
  assert.equal(M.ringState(ctx(), 'restore'), 'normal')
})

test('labels and accessible names say the share, and never the word for the unit', () => {
  assert.equal(M.ringLabel(ctx(), 'normal'), '42%')
  assert.equal(M.ringLabel(ctx({ window: null }), 'unknown'), '108k')
  assert.equal(M.ringLabel(ctx(), 'full'), 'Full')
  assert.equal(M.ringLabel(ctx(), 'pending'), '')
  assert.equal(M.ringAriaLabel(ctx(), 'normal'), 'Context 42% used, 108k of 256k')
  assert.equal(M.ringAriaLabel(ctx({ used: 200_000 }), 'near'), 'Context 78% used, 200k of 256k, compresses soon')
  assert.equal(M.ringAriaLabel(ctx(), 'pending'), 'Context compressed, updates after next reply')
  assert.equal(M.ringAriaLabel(ctx({ window: null }), 'unknown'), '108k context used, window unknown')
  for (const s of ['normal', 'near', 'pending', 'unknown', 'full']) assert.doesNotMatch(M.ringAriaLabel(ctx(), s), /token/i)
})

test('Compress now says why it cannot run', () => {
  assert.equal(M.compressBlock(ctx(), true), 'Wait for the reply to finish')
  assert.equal(M.compressBlock(ctx({ compressed_pending: true }), false), 'Already compressed')
  assert.equal(M.compressBlock(ctx({ can_compress: false }), false), 'Too short to compress')
  assert.equal(M.compressBlock(ctx({ can_compress: false, compress_block: 'short' }), false), 'Too short to compress')
  assert.equal(M.compressBlock(ctx({ can_compress: false, compress_block: 'minimal' }), false), 'Already as small as it can be on this model')
  assert.equal(M.compressBlock(ctx(), false), '')
})

test('the note before sending: compress names both models and windows, restore is muted, none says nothing', () => {
  const from = { name: 'Kimi', window: 256_000 }
  const to = { name: 'Qwen', window: 32_000 }
  assert.deepEqual(M.preSendNote('compress', from, to),
    { tone: 'warning', text: 'Kimi (256k) → Qwen (32k): this chat will be compressed when you send' })
  assert.deepEqual(M.preSendNote('restore', from, to), { tone: 'muted', text: 'Full history will be restored on next send' })
  assert.equal(M.preSendNote('none', from, to), null)
  assert.equal(M.preSendNote('compress', from, { name: 'Qwen', window: null }).text, 'Kimi (256k) → Qwen: this chat will be compressed when you send')
})

// ── the hook: estimate on a picker change, stale replies dropped, Compress now ───────────────

const deferred = () => { let resolve, reject; const p = new Promise((a, b) => { resolve = a; reject = b }); return { p, resolve, reject } }
async function hook(asks) {
  const calls = { context: [], compress: [] }
  const service = {
    conversationContext: (id, model) => { calls.context.push(model); return asks[model].p },
    compressConversation: id => { calls.compress.push(id); return asks.compress.p },
  }
  const { useChatContext } = await load(`${CHAT}useChatContext.ts`, {
    '../../../services': { devtoolsService: service },
    '../../../components/ModelPicker/shortName': { shortModelName: id => id.split('/').pop(), withShortNames: rows => rows },
  })
  return { useChatContext, calls }
}
const catalog = [{ id: 'kimi-k2.7-code', name: 'Kimi', context_window: 256_000 }, { id: 'qwen-32', name: 'Qwen', context_window: 32_000 }]

test('picking a smaller model asks once the picker rests, and the note warns; reverting clears it', async () => {
  mock.timers.enable({ apis: ['setTimeout'] })
  try {
    const asks = { 'qwen-32': deferred(), 'other': deferred() }
    const { useChatContext, calls } = await hook(asks)
    const props = { conversationId: 'c1', scope: 7, context: ctx(), picked: 'kimi-k2.7-code', streaming: false, catalog, onCompressed() {} }
    const h = mount(useChatContext, props)
    assert.equal(h.tree.note, null)
    props.picked = 'qwen-32'; h.render()
    assert.deepEqual(calls.context, [], 'debounced')
    mock.timers.tick(300)
    assert.deepEqual(calls.context, ['qwen-32'])
    asks['qwen-32'].resolve({ context: ctx({ model: 'qwen-32', window: 32_000, threshold: 28_000 }), action: 'compress' })
    await h.settle()
    assert.equal(h.tree.action, 'compress')
    assert.equal(h.tree.context.window, 32_000)
    assert.equal(h.tree.note.text, 'Kimi (256k) → Qwen (32k): this chat will be compressed when you send')
    props.streaming = true; h.render()
    assert.equal(h.tree.note, null, 'a send clears it')
    assert.equal(h.tree.context.window, 32_000, 'the ring holds while the reply streams')
    props.streaming = false; props.picked = 'kimi-k2.7-code'; h.render()
    assert.equal(h.tree.note, null)
    assert.equal(h.tree.context.window, 256_000)
  } finally { mock.timers.reset() }
})

test('a reply for a model no longer picked is ignored', async () => {
  mock.timers.enable({ apis: ['setTimeout'] })
  try {
    const asks = { 'qwen-32': deferred(), 'big-1m': deferred() }
    const { useChatContext, calls } = await hook(asks)
    const props = { conversationId: 'c1', scope: 7, context: ctx(), picked: 'qwen-32', streaming: false, catalog, onCompressed() {} }
    const h = mount(useChatContext, props)
    mock.timers.tick(300)
    props.picked = 'big-1m'; h.render()
    mock.timers.tick(300)
    assert.deepEqual(calls.context, ['qwen-32', 'big-1m'])
    asks['big-1m'].resolve({ context: ctx({ model: 'big-1m', window: 1_000_000 }), action: 'restore' })
    await h.settle()
    asks['qwen-32'].resolve({ context: ctx({ model: 'qwen-32', window: 32_000 }), action: 'compress' })
    await h.settle()
    assert.equal(h.tree.action, 'restore')
    assert.equal(h.tree.note.text, 'Full history will be restored on next send')
    assert.equal(h.tree.context.window, 1_000_000)
  } finally { mock.timers.reset() }
})

test('Compress now: success shows the compressed state and reloads the transcript; failure says so', async () => {
  const asks = { compress: deferred() }
  const { useChatContext } = await hook(asks)
  let reloads = 0
  const h = mount(useChatContext, { conversationId: 'c1', scope: 7, context: ctx(), picked: 'kimi-k2.7-code', streaming: false, catalog, onCompressed: () => { reloads++ } })
  const done = h.tree.compress()
  h.flush()
  assert.equal(h.tree.compressing, true)
  asks.compress.resolve({ context: ctx({ compressed: true, compressed_pending: true }) })
  assert.equal(await done, true)
  await h.settle()
  assert.equal(reloads, 1)
  assert.equal(M.ringState(h.tree.context), 'pending')

  const fail = { compress: deferred() }
  const again = await hook(fail)
  const g = mount(again.useChatContext, { conversationId: 'c1', scope: 7, context: ctx(), picked: 'kimi-k2.7-code', streaming: false, catalog, onCompressed() {} })
  const p = g.tree.compress()
  fail.compress.reject(new Error('500'))
  assert.equal(await p, false)
  await g.settle()
  assert.equal(g.tree.compressError, 'Couldn’t compress. Try again.')
  assert.equal(g.tree.compressing, false)
})

test('a refused compress (409) resolves quietly with the server’s plain sentence, else the generic line', async () => {
  for (const [detail, shown] of [['Too short to compress yet.', 'Too short to compress yet.'],
    ['A reply is still being written.', 'A reply is still being written.'],
    [{ code: 'x' }, 'Couldn’t compress. Try again.'], ['42 tokens', 'Couldn’t compress. Try again.']]) {
    const asks = { compress: deferred() }
    const { useChatContext } = await hook(asks)
    let reloads = 0
    const h = mount(useChatContext, { conversationId: 'c1', scope: 7, context: ctx(), picked: 'kimi-k2.7-code', streaming: false, catalog, onCompressed: () => { reloads++ } })
    const p = h.tree.compress()
    asks.compress.resolve({ refused: detail })
    assert.equal(await p, false)
    await h.settle()
    assert.equal(h.tree.compressError, shown)
    assert.equal(reloads, 0)
  }
})

test('a context the server could not work out leaves the chat’s own on the ring', async () => {
  mock.timers.enable({ apis: ['setTimeout'] })
  try {
    const asks = { 'qwen-32': deferred() }
    const { useChatContext } = await hook(asks)
    const h = mount(useChatContext, { conversationId: 'c1', scope: 7, context: ctx(), picked: 'qwen-32', streaming: false, catalog, onCompressed() {} })
    mock.timers.tick(300)
    asks['qwen-32'].resolve({ context: null, action: 'none' })
    await h.settle()
    assert.equal(h.tree.context.model, 'kimi-k2.7-code')
    assert.equal(h.tree.action, 'none')
    assert.equal(h.tree.note, null)
  } finally { mock.timers.reset() }
})

test('another chat opened: the last one’s estimate never shows on it', async () => {
  mock.timers.enable({ apis: ['setTimeout'] })
  try {
    const asks = { 'qwen-32': deferred() }
    const { useChatContext } = await hook(asks)
    const props = { conversationId: 'c1', scope: 7, context: ctx(), picked: 'qwen-32', streaming: false, catalog, onCompressed() {} }
    const h = mount(useChatContext, props)
    mock.timers.tick(300)
    asks['qwen-32'].resolve({ context: ctx({ model: 'qwen-32', window: 32_000 }), action: 'compress' })
    await h.settle()
    assert.equal(h.tree.context.window, 32_000)
    asks['qwen-32'] = deferred()
    props.conversationId = 'c2'; props.context = ctx({ used: 9_000 }); h.render()
    assert.equal(h.tree.context.used, 9_000, 'its own context until its own estimate lands')
    assert.equal(h.tree.note, null)
  } finally { mock.timers.reset() }
})

test('Compress now finishing after a switch to another chat changes nothing there', async () => {
  const asks = { compress: deferred() }
  const { useChatContext } = await hook(asks)
  const reloaded = []
  const props = { conversationId: 'c1', scope: 7, context: ctx(), picked: 'kimi-k2.7-code', streaming: false, catalog, onCompressed: id => reloaded.push(id) }
  const h = mount(useChatContext, props)
  const done = h.tree.compress()
  h.flush()
  props.conversationId = 'c2'; props.context = ctx({ used: 9_000 }); h.render()
  assert.equal(h.tree.compressing, false)
  asks.compress.resolve({ context: ctx({ compressed: true, compressed_pending: true }) })
  assert.equal(await done, false)
  await h.settle()
  assert.deepEqual(reloaded, [], 'never pulled back to the chat it started on')
  assert.equal(h.tree.context.used, 9_000)
  assert.equal(h.tree.context.compressed_pending, false)
})

test('opening another chat clears the last one’s context at once', async () => {
  const noop = () => {}
  const { useConversationActions } = await load(`${CHAT}conversationActions.ts`, {
    '../../../services': { devtoolsService: { getConversationMessages: () => new Promise(() => {}) }, isWorkspaceScope: () => false },
    '../../../services/devtoolsService': { isWorkspaceScope: () => false },
    './cloudSync': { hostedId: () => null }, './useCloudSync': {},
  })
  let stats = { tokens: 5, input: 3, output: 2, cost: 0, context: ctx() }
  const props = { scope: { projectId: 3 }, streamId: null, readOnly: false, conversations: [], conversationId: 'c1',
    getBuffer: noop, rePin: noop, provisionalKeyRef: { current: null }, setConversationId: noop, setMessages: noop,
    setMessagesLoading: noop, setLoadError: noop, setSelectedModel: noop, newChatToken: 0, openFreshChat: false,
    setConvStats: up => { stats = typeof up === 'function' ? up(stats) : up } }
  const h = mount(useConversationActions, props)
  h.tree.loadConversation('c2')
  assert.equal(stats.context, null)
})

test('a teammate’s hosted chat, or one being taken in, also clears the last one’s context', async () => {
  const noop = () => {}
  const { useConversationActions } = await load(`${CHAT}conversationActions.ts`, {
    '../../../services': { devtoolsService: { getConversationMessages: () => new Promise(() => {}) } },
    '../../../services/devtoolsService': { isWorkspaceScope: () => true },
    './cloudSync': { hostedId: id => (id.startsWith('h') ? id : null) },
    './useCloudSync': { readHosted: () => new Promise(() => {}), importHosted: () => new Promise(() => {}) },
  })
  for (const mine of [false, true]) {
    let stats = { tokens: 5, input: 3, output: 2, cost: 0, context: ctx() }
    const props = { scope: { workspaceId: 9 }, streamId: null, readOnly: false, conversations: [{ id: 'h1', model: 'm', mine }],
      conversationId: 'c1', getBuffer: noop, rePin: noop, provisionalKeyRef: { current: null }, setConversationId: noop,
      setMessages: noop, setMessagesLoading: noop, setLoadError: noop, setSelectedModel: noop, newChatToken: 0,
      openFreshChat: false, refreshConversations: noop, setConvStats: up => { stats = typeof up === 'function' ? up(stats) : up } }
    mount(useConversationActions, props).tree.handleSelectConversation('h1')
    assert.equal(stats.context, null, mine ? 'taken in' : 'read where it is')
  }
})

test('the reload after Compress now keeps its result on the ring until the transcript’s own lands', async () => {
  const asks = { compress: deferred() }
  const { useChatContext } = await hook(asks)
  const props = { conversationId: 'c1', scope: 7, context: ctx(), picked: 'kimi-k2.7-code', streaming: false, catalog, onCompressed() {} }
  const h = mount(useChatContext, props)
  const done = h.tree.compress()
  asks.compress.resolve({ context: ctx({ compressed: true, compressed_pending: true }) })
  await done
  await h.settle()
  props.context = null; h.render()
  assert.equal(h.tree.context.compressed_pending, true, 'the interim null keeps it')
  props.context = ctx({ used: 50_000, compressed: true }); h.render()
  assert.equal(h.tree.context.used, 50_000, 'the transcript’s own replaces it')
})

test('the popover names the model as the picker does, never by its raw id', async () => {
  const { useChatContext } = await hook({})
  const name = c => mount(useChatContext, { conversationId: 'c1', scope: 7, context: c, picked: c.model, streaming: false, catalog, onCompressed() {} }).tree.modelName
  assert.equal(name(ctx({ model: 'endpoint/stub-8k', model_label: 'Stub 8k' })), 'Stub 8k')
  assert.equal(name(ctx()), 'Kimi', 'the catalog row’s name')
  assert.equal(name(ctx({ model: 'endpoint/stub-8k' })), 'stub-8k', 'the short name')
})

// ── the ring and its popover ─────────────────────────────────────────────────────────────────

const { ContextRing, ContextNote } = await load(`${CHAT}ContextRing.tsx`)
const view = (over = {}) => ({ context: ctx(), modelName: 'Kimi', real: ctx(), action: 'none', note: null, compress: async () => true,
  compressing: false, compressError: null, ...over })
const ring = (v, streaming = false) => mount(ContextRing, { view: view(v), streaming }).tree

test('the ring names its state; the popover carries the meter and the numbers', () => {
  const tree = ring()
  const trigger = [...walk(tree)].find(n => n.props?.['aria-haspopup'] === 'dialog')
  assert.equal(trigger.props['aria-label'], 'Context 42% used, 108k of 256k')
  const meter = [...walk(tree)].find(n => n.props?.role === 'meter')
  assert.equal(meter.props['aria-valuenow'], 108_000)
  assert.equal(meter.props['aria-valuemax'], 256_000)
  assert.equal(meter.props['aria-valuetext'], '108k of 256k, 42%')
  const shown = text(tree)
  assert.match(shown, /108k \/ 256k/)
  assert.match(shown, /Compresses at 240k · 132k left/)
  assert.match(shown, /Model\s*Kimi/)
  assert.doesNotMatch(shown, /kimi-k2\.7-code/)
  assert.doesNotMatch(shown, /token/i)
  assert.equal(ring({ context: ctx({ used: 0 }) }), null, 'a new empty chat shows no ring')
})

test('a chat already as small as the model allows says the instructions fill it, not that it compresses soon', () => {
  const tight = ctx({ used: 5_000, window: 8_192, threshold: 4_096, compressed: true, can_compress: false, compress_block: 'minimal' })
  assert.equal(M.ringState(tight), 'near', 'the ring stays amber')
  assert.equal(M.stateLine(tight, 'near'), 'This model’s window is nearly filled by the chat’s instructions — a larger model gives more room')
  assert.equal(M.stateLine({ ...tight, used: 4_000 }, 'near'), 'Compresses soon')
  assert.equal(M.stateLine(ctx({ used: 200_000 }), 'near'), 'Compresses soon')
  assert.equal(M.stateLine(ctx(), 'normal'), '')
  const tree = ring({ context: tight, real: tight })
  const shown = text(tree)
  assert.match(shown, /nearly filled by the chat’s instructions/)
  assert.doesNotMatch(shown, /Compresses soon/)
  assert.match(shown, /Already as small as it can be on this model/)
  assert.match(shown, /· 0 left/)
  assert.doesNotMatch(shown, /token/i)
})

test('full on a model whose window nobody says: the amount used, never “of 0”', () => {
  const blind = ctx({ window: null })
  assert.equal(M.ringState(blind, 'compress'), 'full')
  assert.equal(M.ringAriaLabel(blind, 'full'), 'Context full, 108k used, compresses when you send')
  const tree = ring({ context: blind, action: 'compress' })
  assert.match(text(tree), /108k used/)
  assert.doesNotMatch(text(tree), /\/ 0|of 0/)
  assert.equal([...walk(tree)].find(n => n.props?.role === 'meter'), undefined)
})

test('near, compressed, unknown and full each say so', () => {
  assert.match(text(ring({ context: ctx({ used: 200_000 }) })), /Compresses soon/)
  const pending = ring({ context: ctx({ compressed_pending: true }), real: ctx({ compressed_pending: true }) })
  assert.match(text(pending), /Compressed · updates after next reply/)
  assert.equal([...walk(pending)].find(n => n.props?.role === 'meter'), undefined)
  const unknown = ring({ context: ctx({ window: null }) })
  assert.match(text(unknown), /108k used/)
  assert.match(text(unknown), /Window unknown/)
  assert.equal([...walk(unknown)].find(n => n.props?.role === 'meter'), undefined, 'no meter without a window')
  assert.match(text(ring({ action: 'compress' })), /Full/)
})

test('Compress now stays focusable when it cannot run, and says why', () => {
  const button = tree => all(tree, 'Button', /Compress/).pop()
  for (const [v, streaming, why] of [[{}, true, 'Wait for the reply to finish'],
    [{ context: ctx({ compressed_pending: true }), real: ctx({ compressed_pending: true }) }, false, 'Already compressed'],
    [{ real: ctx({ can_compress: false }) }, false, 'Too short to compress']]) {
    const tree = ring(v, streaming)
    assert.equal(button(tree).props['aria-disabled'], true)
    assert.equal(button(tree).props.disabled, undefined)
    assert.match(text(tree), new RegExp(why))
  }
  assert.equal(button(ring()).props['aria-disabled'], undefined)
  const busy = ring({ compressing: true })
  assert.match(text(button(busy)), /Compressing…/)
  assert.equal(button(busy).props['aria-busy'], true)
  assert.match(text(ring({ compressError: 'Couldn’t compress. Try again.' })), /Couldn’t compress\. Try again\./)
})

test('the note sits under the mode row as a status line', () => {
  assert.equal(ContextNote({ note: null }), null)
  const note = ContextNote({ note: { tone: 'warning', text: 'Kimi (256k) → Qwen (32k): this chat will be compressed when you send' } })
  assert.equal(note.props.role, 'status')
  assert.match(text(note), /compressed when you send/)
})

test('the compressed divider’s copy and its disclosure', async () => {
  const { CompactDivider, compactLabel } = await load(`${CHAT}CompactDivider.tsx`)
  assert.equal(compactLabel(false), 'Conversation compressed · show summary')
  assert.equal(compactLabel(true), 'Conversation compressed · hide summary')
  const h = mount(CompactDivider, { summary: 'Earlier: we chose Postgres.' })
  const toggle = () => all(h.tree, 'Button')[0]
  assert.equal(toggle().props['aria-expanded'], false)
  assert.match(text(toggle()), /show summary/)
  toggle().props.onClick()
  h.flush()
  assert.equal(toggle().props['aria-expanded'], true)
  assert.ok([...walk(h.tree)].some(n => n.props?.id === toggle().props['aria-controls']))
})

test('the composer row: picker, ring, then Cost; Cost’s tooltip carries only its note', () => {
  const row = readFileSync(join(CHAT, 'composerModeRow.tsx'), 'utf8')
  assert.ok(row.indexOf('<ModelPicker') < row.indexOf('{contextRing}') && row.indexOf('{contextRing}') < row.indexOf('{showCost'))
  assert.doesNotMatch(row, /Tokens \{convStats/)
})

// ── the done frame carries the context, last ─────────────────────────────────────────────────

test('a done frame’s context reaches onDone', async () => {
  const { transformSync } = createRequire(import.meta.url)('esbuild')
  const out = mkdtempSync(join(tmpdir(), 'chat-context-'))
  const SRC = fileURLToPath(new URL('../src/services/devtoolsService/', import.meta.url))
  const ts = f => transformSync(readFileSync(join(SRC, f), 'utf8'), { loader: 'ts', format: 'esm' }).code
  writeFileSync(join(out, 'axios_stub.mjs'), 'export default {}\nexport const csrfHeaders = () => ({})\n')
  writeFileSync(join(out, 'apiError_stub.mjs'), 'export async function responseDetail(_r, fb) { return fb }\n')
  writeFileSync(join(out, 'chatTypes.mjs'), ts('chatTypes.ts'))
  writeFileSync(join(out, 'clientId.mjs'), transformSync(readFileSync(fileURLToPath(new URL('../src/utils/clientId.ts', import.meta.url)), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  writeFileSync(join(out, 'streamingApi.mjs'), ts('streamingApi.ts')
    .replace(/(['"])\.\.\/axios\1/, "'./axios_stub.mjs'")
    .replace(/(['"])\.\.\/\.\.\/utils\/clientId\1/, "'./clientId.mjs'")
    .replace(/(['"])\.\.\/\.\.\/utils\/apiError\1/, "'./apiError_stub.mjs'")
    .replace(/(['"])\.\/chatTypes\1/, "'./chatTypes.mjs'"))
  globalThis.window.__VARIC_API_BASE__ = 'http://x'
  const { streamingApi } = await import(join(out, 'streamingApi.mjs'))
  const frame = (f) => {
    globalThis.fetch = async () => new Response(`data: ${JSON.stringify(f)}\n\n`)
    return new Promise(resolve => streamingApi.streamChatMessage(null, 'hi', 1, () => {}, () => {},
      (...args) => resolve(args), e => resolve(['error', e]), '', null, []))
  }
  const got = await frame({ done: true, conversation_id: 'c1', message_id: 'm1', compacted: false, context: ctx() })
  assert.deepEqual(got[8], ctx())
  assert.equal((await frame({ done: true, conversation_id: 'c1', message_id: 'm1' }))[8], undefined)
})

test('Send waits while Compress now folds this chat', () => {
  const src = readFileSync(join(CHAT, 'Composer.tsx'), 'utf8')
  assert.match(src, /const canSend = [^\n]*\n\s*&& !ctxView\.compressing/)
})
