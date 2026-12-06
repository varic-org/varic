/**
 * WHAT THE COMPOSER HAS SELECTED IS SOMETHING THAT ANSWERS — found with real keys, 2026-10-06.
 *
 *   A. A project with nothing connected: the picker disabled every row, "Project default"
 *      included, and the composer kept it selected and SENT on it — a 400 from the server
 *      ("Claude is not connected for this project yet…"). The composer now refuses to send
 *      what the picker refuses to offer, says why in the picker's words, and offers the
 *      Connect that fixes it.
 *   D. A model picked on one project stayed the composer's selection on the next one, where
 *      it could not run: the pick was the chat pane's, and the pane outlives a project
 *      switch. A pick belongs to the project it was made on, and one that cannot run here
 *      falls back to this project's default.
 *
 * The server half (which model IS the default, '' when nothing answers) is
 * `services/backend/devtools/tests/test_chat_default_model.py`.
 *
 * Run: npm test -w apps/frontend
 */
import { bundleTo, loadTs } from '../test-support/ts_bundle.mjs'
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const read = rel => readFileSync(join(here, rel), 'utf8')
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'chat-send-gate-'))
const file = join(out, 'catalog.mjs')
const P = await loadTs('../src/components/ModelPicker/catalog.ts')

const row = (id, provider, runtime, capabilities = []) => ({ id, name: id, provider, runtime, capabilities })
const HAIKU = row('haiku', 'anthropic', 'claude')
const LUNA = row('luna', 'openai', 'codex')
const OWN = row('endpoint/qwen', 'endpoint', 'endpoint')
const EMBED = row('endpoint/embed', 'endpoint', 'endpoint', ['embedding'])
const MODELS = [HAIKU, LUNA]
const EVERY = ['claude', 'codex', 'endpoint', 'pi']
const on = (connectedProviders, runnableRuntimes = EVERY) => ({ connectedProviders, runnableRuntimes })

// ── A. the composer does not send what cannot answer ────────────────────────────────

test('nothing connected: the project default cannot be sent, and any AI would fix it', () => {
  for (const served of ['', undefined, 'haiku']) {
    assert.deepEqual(P.sendBlock({ model: '', defaultModel: served }, MODELS, on([])),
      { reason: P.NOTHING_CONNECTED, provider: null, any: true, chooseAI: false }, String(served))
  }
  // The picker's own header opens with the same sentence.
  assert.ok(P.CONNECT_AN_AI.startsWith(P.NOTHING_CONNECTED))
})

test('the server names no default: nothing this project connected can answer', () => {
  // e.g. the one thing connected is a server that only serves an embedding model.
  assert.deepEqual(P.sendBlock({ model: '', defaultModel: '' }, [HAIKU, EMBED], on([])),
    { reason: P.NOTHING_ANSWERS, provider: null, any: true, chooseAI: false })
})

test('a default that resolves to a vendor this project has not connected names that vendor', () => {
  assert.deepEqual(P.sendBlock({ model: '', defaultModel: 'haiku' }, [...MODELS, OWN], on([])),
    { reason: 'Needs your Anthropic connection.', provider: 'anthropic', any: false, chooseAI: false })
})

test('a picked model whose vendor is not connected is not sent either', () => {
  assert.deepEqual(P.sendBlock({ model: 'luna', defaultModel: 'haiku' }, MODELS, on(['anthropic'])),
    { reason: 'Needs your OpenAI connection.', provider: 'openai', any: false, chooseAI: false })
})

test('a model this server does not run in chat has a reason and no Connect to offer', () => {
  assert.deepEqual(P.sendBlock({ model: 'luna' }, MODELS, on(['anthropic', 'openai'], ['claude'])),
    { reason: 'Not available here yet.', provider: null, any: false, chooseAI: false })
})

test('what can answer is sent', () => {
  assert.equal(P.sendBlock({ model: '', defaultModel: 'haiku' }, MODELS, on(['anthropic'])), null)
  assert.equal(P.sendBlock({ model: 'luna', defaultModel: 'haiku' }, MODELS, on(['anthropic', 'openai'])), null)
  // A project whose only connection is its own server: the default is that server's model.
  assert.equal(P.sendBlock({ model: '', defaultModel: OWN.id }, [...MODELS, OWN], on([])), null)
  // An id no catalog carries (a BYO id) is the server's to judge.
  assert.equal(P.sendBlock({ model: 'my-own-id' }, MODELS, on(['anthropic'])), null)
})

test('nothing is blocked on an answer that has not arrived', () => {
  assert.equal(P.sendBlock({ model: '' }, [], on([])), null, 'the catalog')
  assert.equal(P.sendBlock({ model: '' }, MODELS, on(null)), null, 'the connections')
  assert.equal(P.sendBlock({ model: 'luna' }, MODELS, on(undefined)), null, 'a failed read filters nothing')
  // The server has not said which default yet, and something IS connected.
  assert.equal(P.sendBlock({ model: '', defaultModel: undefined }, MODELS, on(['openai'])), null)
})

// ── D. a pick belongs to its project, and to what runs there ────────────────────────

test('switching project drops the pick made on the other one', () => {
  const pick = { projectId: 3, model: 'haiku' }
  assert.equal(P.pickFor(pick, 3), 'haiku')
  assert.equal(P.pickFor(pick, 2), '', 'project 2 starts on its own default')
})

test('a remembered pick that cannot run on this project falls back to its default', () => {
  // Haiku was picked; this project holds only an OpenAI key.
  assert.equal(P.validPick('haiku', MODELS, on(['openai'])), '')
  assert.equal(P.validPick('luna', MODELS, on(['openai'])), 'luna')
  // The key was removed while the chat was open.
  assert.equal(P.validPick('luna', MODELS, on([])), '')
  // This server stopped running that kind of model in chat.
  assert.equal(P.validPick('luna', MODELS, on(['openai'], ['claude'])), '')
})

test('a pick is never dropped on an answer that has not arrived, or for an id of the person\'s own', () => {
  assert.equal(P.validPick('haiku', MODELS, on(null)), 'haiku')
  assert.equal(P.validPick('haiku', MODELS, on(undefined)), 'haiku')
  assert.equal(P.validPick('luna', MODELS, { connectedProviders: ['openai'], runnableRuntimes: undefined }), 'luna')
  assert.equal(P.validPick('haiku', [], on(['openai'])), 'haiku')
  assert.equal(P.validPick('my-own-id', MODELS, on(['openai'])), 'my-own-id')
  assert.equal(P.validPick('', MODELS, on([])), '')
})

test('a kept model of a server since disconnected, with nothing connected: it says so and cannot be sent', () => {
  // Its row left the catalog with the server, so no row can say why; nothing connected still does.
  assert.deepEqual(P.sendBlock({ model: 'endpoint/gone', defaultModel: '' }, MODELS, on([])),
    { reason: P.NOTHING_CONNECTED, provider: null, any: true, chooseAI: false })
  assert.equal(P.validPick('endpoint/gone', MODELS, on([])), '', 'and the chat falls back off it')
  assert.equal(P.sendBlock({ model: 'endpoint/gone' }, MODELS, on(null)), null, 'not while connections load')
  assert.equal(P.validPick('my-own-id', MODELS, on(['openai'])), 'my-own-id', 'something connected: the server judges it')
})

// ── the wiring ───────────────────────────────────────────────────────────────────────

test('the composer cannot send while its selection is blocked, and offers the Connect', () => {
  const composer = read('../src/pages/DevToolsPage/ChatTab/Composer.tsx')
  assert.match(composer, /const blocked = sendBlock\(/)
  assert.match(composer, /const canSend = [^\n]*&& !blocked\b/)
  assert.match(composer, /renderSendBlock\(\{ blocked, connect, chooseAI: openHarness \}\)/)
  const strip = read('../src/pages/DevToolsPage/ChatTab/composerBlocked.tsx')
  assert.match(strip, /connect\.connectAny\(\)/)
  assert.match(strip, /connect\.connect\(provider\)/)
  assert.match(strip, /Connect an AI provider/)
  assert.match(strip, /Choose AI/)
})

// ── no AI chosen: Project default refuses in the server's sentence; a pick by name runs ──

test('no AI chosen: Project default says NO_AI and offers Choose AI, while a picked model is sent', () => {
  assert.equal(P.NO_AI, 'No AI chosen for this project — pick one in Settings → AI')
  for (const served of ['', undefined]) {
    assert.deepEqual(P.sendBlock({ model: '', defaultModel: served, noAI: true }, MODELS, on(['openai'])),
      { reason: P.NO_AI, provider: null, any: false, chooseAI: true }, String(served))
  }
  assert.equal(P.sendBlock({ model: 'luna', noAI: true }, MODELS, on(['openai'])), null)
  assert.equal(P.blockedBy(HAIKU, on(['openai'])), 'Needs your Anthropic connection', 'only unconnected rows are greyed')
  assert.equal(P.blockedBy(LUNA, on(['openai'])), null)
})

test('nothing connected at all reads one sentence whether or not an AI was chosen', () => {
  for (const noAI of [true, false, undefined]) {
    assert.deepEqual(P.sendBlock({ model: '', noAI }, MODELS, on([])),
      { reason: P.NOTHING_CONNECTED, provider: null, any: true, chooseAI: false }, String(noAI))
  }
})

test('the picker lists connected providers first, then by name — no vendor first by choice', () => {
  const GEM = row('gem', 'google', 'pi')
  const order = m => P.neutralOrder(m, on(['openai']).connectedProviders).map(r => r.provider)
  assert.deepEqual(order([HAIKU, LUNA, GEM]), ['openai', 'anthropic', 'google'])
  assert.deepEqual(P.neutralOrder([HAIKU, LUNA, OWN, GEM], undefined).map(r => r.provider),
    ['anthropic', 'google', 'endpoint', 'openai'], 'by name: Anthropic, Google, My model, OpenAI')
})

test('the chat keeps its pick per project and re-checks it against what this project runs', () => {
  const state = read('../src/pages/DevToolsPage/ChatTab/chatState.ts')
  assert.match(state, /const selectedModel = pick\.scope === scope \? pickFor\(pick, projectId\) : readPick\(scope\)/)
  assert.match(state, /setPick\(\{ projectId, scope, model, dropped: '' \}\)/)
  const models = read('../src/pages/DevToolsPage/ChatTab/modelState.ts')
  assert.match(models, /validPick\(selectedModel, catalog, \{ connectedProviders: sendable, runnableRuntimes: servedRuntimes \}\)/)
})

test('the picker disables Project default on the same answer, with the Connect in its pane', () => {
  const picker = read('../src/components/ModelPicker/index.tsx')
  assert.match(picker, /sendBlock\(\s*\{ model: '', defaultModel: inherit\.resolvedModelId, noAI: inherit\.noAI \}/)
  const list = read('../src/components/ModelPicker/list.tsx')
  assert.match(list, /disabled=\{!!inheritBlock\}/)
  const detail = read('../src/components/ModelPicker/detail.tsx')
  assert.match(detail, /inheritBlock\.any/)
  assert.match(detail, /runConnectAny\(\)/)
  // '' is the server saying "nothing answers" — it must reach the picker, not be dropped.
  assert.match(read('../src/pages/DevToolsPage/ChatTab/composerModeRow.tsx'),
    /resolvedDefaultModelId !== undefined \? \{ resolvedModelId: resolvedDefaultModelId \}/)
})

test('only a gateway connected: that is a connection, and with nothing picked the composer asks for a model, not a provider', () => {
  const on = connectedProviders => ({ connectedProviders })
  // Found by the owner 2026-12-05: OpenRouter connected, and the composer still said "Nothing is connected yet."
  assert.equal(P.nothingConnected(MODELS, ['openrouter']), false)
  assert.equal(P.nothingConnected(MODELS, []), true)
  assert.deepEqual(P.sendBlock({ model: '', defaultModel: '' }, MODELS, on(['openrouter'])),
    { reason: 'Choose a model below: OpenRouter has no default one.', provider: null, any: false, chooseAI: false })
  // ...also when the project chose no AI: Settings → AI has no built-in for a gateway to choose.
  assert.equal(P.sendBlock({ model: '', noAI: true }, MODELS, on(['openrouter'])).chooseAI, false)
  assert.equal(P.sendBlock({ model: '', noAI: true }, MODELS, on(['openrouter', 'anthropic'])).reason, P.NO_AI)
  // A model picked on the gateway is no catalog row: nothing blocks it here.
  assert.equal(P.sendBlock({ model: 'openrouter/openai/gpt-4o-mini', defaultModel: '' }, MODELS, on(['openrouter'])), null)
  // With a vendor connected as well, the usual sentence stands.
  assert.equal(P.sendBlock({ model: '', defaultModel: '' }, MODELS, on(['openrouter', 'anthropic'])).reason, P.NOTHING_ANSWERS)
})

test('the picker lists what is connected first, a usable gateway row with it, then the rest', () => {
  const src = read('../src/components/ModelPicker/index.tsx')
  assert.match(src, /\[\.\.\.out\.filter\(g => g\.connected\), \.\.\.out\.filter\(g => !g\.connected\)\]/)
  assert.match(src, /gw\.rows\.filter\(r => r\.state === 'ok'\)\.map\(r => r\.key\)\),\n\s+\.\.\.groups\.filter\(g => !g\.connected\)/)
  assert.match(read('../src/components/ModelPicker/list.tsx'), /\{\[true, false\]\.map\(on => \(/)
})
