// R556/R560: the workspace AI Chat is a chat with NO project, and every chat is private to its
// author until shared. Before this, the workspace level rendered ChatTab with `projectId ?? 0`,
// so every call went to /projects/0/ and 404'd (listHarnesses(0), getCredentialStatus(0),
// connectionService.list(0)), and the conversation list never loaded.
//
// chatApi.ts is transpiled and RUN against a recording fake of the axios instance: a scope is
// a project id (the project's routes, `?project_id=`) or `{ workspaceId }` (the workspace's
// routes). The React wiring has no component runner here (rulebook: vitest is
// apps/extension only), so it is held by SOURCE-TEXT assertions.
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
const SRC = join(here, '../src')
const read = (rel) => readFileSync(join(SRC, rel), 'utf8')
const ts = (code) => transformSync(code, { loader: 'ts', format: 'esm' }).code

const out = mkdtempSync(join(tmpdir(), 'chat-scope-'))
const typesFile = join(out, 'chatTypes.mjs')
writeFileSync(typesFile, ts(read('services/devtoolsService/chatTypes.ts')))
const apiFile = join(out, 'chatApi.mjs')
writeFileSync(apiFile, ts(read('services/devtoolsService/chatApi.ts'))
  .replace(/import api from ['"]\.\.\/axios['"];?/, 'const api = globalThis.__fakeApi;')
  .replace(/from ['"]\.\/chatTypes['"]/, `from ${JSON.stringify(typesFile)}`))

const calls = []
const record = (method) => (url, ...rest) => {
  const config = method === 'get' || method === 'delete' ? rest[0] : rest[1]
  calls.push({ method, url, params: config?.params ?? {} })
  return Promise.resolve({ data: {} })
}
globalThis.__fakeApi = Object.fromEntries(['get', 'post', 'patch', 'delete', 'put'].map(m => [m, record(m)]))
const { chatApi } = await import(apiFile)
const { isWorkspaceScope, scopeKey } = await import(typesFile)

const last = async (call) => { calls.length = 0; await call(); return calls[0] }
const WS = { workspaceId: 3 }

test('a project id is a project scope; { workspaceId } is the workspace', () => {
  assert.equal(isWorkspaceScope(7), false)
  assert.equal(isWorkspaceScope(WS), true)
})

test('the workspace AI Chat lists the workspace’s chats, never project 0', async () => {
  assert.deepEqual(await last(() => chatApi.listConversations(WS)),
    { method: 'get', url: '/api/devtools/workspaces/3/conversations/', params: {} })
  assert.deepEqual(await last(() => chatApi.listConversations(7, 2)),
    { method: 'get', url: '/api/devtools/conversations/', params: { project_id: 7, stream_id: 2 } })
})

test('every conversation route follows its scope', async () => {
  const cases = [
    [() => chatApi.getConversationMessages('c1', WS), 'get', '/api/devtools/workspaces/3/conversations/c1/messages/'],
    [() => chatApi.renameConversation('c1', 'x', WS), 'patch', '/api/devtools/workspaces/3/conversations/c1/'],
    [() => chatApi.setConversationSources('c1', [], WS), 'patch', '/api/devtools/workspaces/3/conversations/c1/'],
    [() => chatApi.togglePinConversation('c1', WS), 'patch', '/api/devtools/workspaces/3/conversations/c1/toggle-pin/'],
    [() => chatApi.deleteConversation('c1', WS), 'delete', '/api/devtools/workspaces/3/conversations/c1/'],
  ]
  for (const [call, method, url] of cases) {
    assert.deepEqual(await last(call), { method, url, params: {} })
  }
  assert.deepEqual(await last(() => chatApi.getConversationMessages('c1', 7)),
    { method: 'get', url: '/api/devtools/conversations/c1/messages/', params: { project_id: 7 } })
})

test('share, unshare and copy go through the workspace whatever project the chat is about', async () => {
  for (const [fn, tail] of [['shareConversation', 'share'], ['unshareConversation', 'unshare'], ['copyConversation', 'copy']]) {
    const call = await last(() => chatApi[fn]('c1', 3))
    assert.equal(call.method, 'post')
    assert.equal(call.url, `/api/devtools/workspaces/3/conversations/c1/${tail}/`)
  }
})

test('a send and a stop with no project go to the workspace’s chat routes', () => {
  const s = read('services/devtoolsService/streamingApi.ts')
  assert.match(s, /\/api\/devtools\/workspaces\/\$\{scope\.workspaceId\}\/chat\/stream\//)
  assert.match(s, /\/api\/devtools\/workspaces\/\$\{scope\.workspaceId\}\/chat\/stop\//)
})

test('the workspace level no longer hands ChatTab project 0', () => {
  const panes = read('pages/DevToolsPage/panes.tsx')
  const chat = panes.slice(panes.indexOf('function renderChatTab'))
  assert.doesNotMatch(chat, /projectId=\{projectId \?\? 0\}/)
  assert.match(chat, /scope=\{chatScope\}/)
  const models = read('pages/DevToolsPage/ChatTab/modelState.ts')
  assert.match(models, /heldProviders\(projectId, workspaceId\)/, 'a workspace chat reads the workspace’s keys')
  assert.match(read('components/ConnectProvider/held.ts'), /getWorkspaceKeys\(workspaceId\)/)
  assert.match(models, /listHarnesses\(projectId, workspaceId\)/, 'a workspace chat lists the workspace’s harness models')
  const sources = read('pages/DevToolsPage/ChatTab/sourcesState.ts')
  assert.match(sources, /connectionService\.list\(scope\)/, 'a workspace chat lists the workspace’s connections')
  assert.doesNotMatch(sources, /setConnections\(\[\]\)/)
  const index = read('pages/DevToolsPage/index.tsx')
  assert.match(index, /useRoomConversations\(chatScope,/)
})

test('a teammate’s shared chat is read-only with a copy, and listed apart', () => {
  const tab = read('pages/DevToolsPage/ChatTab/index.tsx')
  assert.match(tab, /activeSummary\?\.mine === false/)
  assert.match(tab, /const readOnly = streamReadOnly \|\| sharedBy !== null/)
  assert.match(read('pages/DevToolsPage/ChatTab/ReadOnlyStrip.tsx'), /Copy to my chats/)
  const sidebar = read('pages/DevToolsPage/ChatTab/ConversationSidebar.tsx')
  assert.match(sidebar, /sectionLabel\('Shared with me'\)/)
  assert.match(sidebar, /aria-label=\{shared \? 'Make conversation private' : 'Share conversation with workspace'\}/)
})

test('a chat buffer belongs to its project or workspace: a switch never shows the last one’s chat', () => {
  assert.notEqual(scopeKey(7), scopeKey({ workspaceId: 7 }))
  assert.equal(scopeKey(7), scopeKey(7))
  assert.match(read('pages/DevToolsPage/ChatTab/types.ts'), /\n {2}scope: string/)
  const actions = read('pages/DevToolsPage/chatActions.ts')
  assert.equal((actions.match(/scope: scopeKey\((chatScope|projectId)\)/g) ?? []).length, 2, 'both buffer births stamp the scope')
  // The filtering itself is behaviour-tested in chat_buffers.test.mjs; here, that the hook uses it.
  assert.match(actions, /findActive\(chatBuffersRef\.current, scope, streamId\)/)
  assert.match(actions, /dismissBuffers\(chatBuffersRef\.current, scope, streamId\)/)
  assert.match(actions, /sweepProvisional\(chatBuffersRef\.current, scopeKey\(chatScope\), args\.streamId, key\)/)
  const life = read('pages/DevToolsPage/ChatTab/lifecycle.ts')
  assert.equal((life.match(/const at = `\$\{scopeKey\(scope\)\}\|\$\{sid\}`/g) ?? []).length, 2, 'reset and rebind key on scope + stream')
  assert.match(life, /setConvStats\(\{ tokens: 0, input: 0, output: 0, cost: 0 \}\)/)
  const page = read('pages/DevToolsPage/index.tsx')
  // The open-target carries the room it was set in and reads as null anywhere else (#1090).
  assert.match(page, /const roomKey = `\$\{projectId\}\|\$\{streamParam\}`/)
  assert.match(page, /pendingOpen\?\.room === roomKey \? pendingOpen\.id : null/)
  assert.match(page, /activeConvKeyRef\.current = null\n {2}\}, \[streamParam, projectId\]\)/)
})

test('Stop reaches a workspace chat the desktop backend runs, and the stopped chat stays listed', () => {
  const actions = read('pages/DevToolsPage/chatActions.ts')
  assert.match(actions, /const localTurn = isLocal \|\| \(chatScope !== null && isWorkspaceScope\(chatScope\) && isAppBackendHost\(\)\)/)
  assert.match(actions, /localTurn, {2}\/\/ arms the byte-silence watchdog/)
  const stream = read('services/devtoolsService/streamingApi.ts')
  // Every send carries a key and every Stop says it: the page's guess at the plane decides nothing.
  assert.match(stream, /const turnKey = crypto\.randomUUID\(\)\n {4}sentTurns\.set\(controller, turnKey\)/)
  assert.match(stream, /else if \(parsed\.conversation_id\) onConversation\?\.\(parsed\.conversation_id\)/)
  assert.match(actions, /\(convId\) => \{ rekey\(convId\); bumpBuffers\(\) \}/, 'the early frame re-keys the buffer')
  const conv = read('pages/DevToolsPage/ChatTab/conversationActions.ts')
  assert.match(conv, /if \(activeConvKey\) stopChatStream\(activeConvKey\)\n {4}refreshConversations\(\)/)
  assert.match(actions, /attachTrace\(last, b\.trace, \{ startedAt: b\.traceStartedAt, runtime: b\.traceRuntime, stopped: true \}\)/)
  assert.doesNotMatch(actions.slice(actions.indexOf('const stopChatStream')), /if \(b\.trace\.length\)/, 'a stop with no steps yet still leaves its marker')
  // The marker sits in the trace slot ABOVE the bubble: the header says '— stopped', and a
  // stop before any step says 'Stopped' there instead.
  const transcript = read('pages/DevToolsPage/ChatTab/transcript.tsx')
  // CALLED, not rendered: a <DoneTrace> element would remount the trace at the done frame (R138).
  assert.equal((transcript.match(/\{doneTrace\(events, msg\.trace\)\}/g) ?? []).length, 2)
  assert.ok(!transcript.includes('<DoneTrace'), 'never a component: it would reset the open trace')
  assert.ok(transcript.indexOf('doneTrace(') < transcript.indexOf('<MessageBubble', transcript.indexOf('doneTrace(')))
  const turn = read('pages/DevToolsPage/ChatTab/TurnTrace.tsx')
  assert.match(turn, /failed \? ' — failed' : stopped \? ' — stopped' : ''/)
  assert.match(turn, /return trace\?\.stopped \? <Text textStyle="caption" color="fg\.muted" mb="10px">Stopped<\/Text> : null/)
  assert.match(read('pages/DevToolsPage/index.tsx'), /bufferAt\(chatBuffersRef\.current, convKey\)/, 'a reader on the old key still finds a re-keyed buffer')
})
