/**
 * NOTHING IS OFFERED AND THEN REFUSED — the frontend half, found with real keys (2026-10-06).
 *
 *   1. A key saved in Integrations → OpenAI landed in a connection row no run reads. The slot
 *      said "Saved", the chat picker kept GPT disabled and a send answered "No openai API
 *      key". One store now: the project's `provider_keys`, the one every lane reads.
 *   2. A project with NOTHING connected offered every row and refused each at send:
 *      "nothing connected" was read as "don't filter". Not-loaded and nothing-connected are
 *      different answers now.
 *   3. The GPT effort dial was drawn in chat and changed nothing on the wire. The server says
 *      which runtimes apply an effort in chat; a row outside that list draws no dial.
 *   4. The effort stuck across a model switch (Sonnet's `high` became GPT's `medium`).
 *
 * Run: npm test -w apps/frontend
 */
import { bundleTo, loadTs } from '../test-support/ts_bundle.mjs'
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
import { loadDir } from '../test-support/ts_dir.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const read = rel => readFileSync(join(here, rel), 'utf8')
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'model-access-truth-'))

const load = async (rel, name) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(read(rel), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const P = await loadTs('../src/components/ModelPicker/catalog.ts')
const S = await loadDir(join(here, '../src/pages/DevToolsPage/IntegrationsTab/credentialState'))

const row = (id, provider, runtime, extra = {}) => ({ id, name: id, provider, runtime, capabilities: [], ...extra })
const SONNET = row('sonnet', 'anthropic', 'claude', {
  reasoning_levels: ['low', 'medium', 'high', 'max'], default_reasoning_level: 'high',
})
const SOL = row('sol', 'openai', 'codex', {
  reasoning_levels: ['none', 'low', 'medium', 'high'], default_reasoning_level: 'medium',
})
const FLASH = row('flash', 'google', 'pi')

// ── 1. one store for an OpenAI / Gemini key ─────────────────────────────────────────

test('an OpenAI or Gemini slot writes the project key, held or not', () => {
  // It used to be the project's key only when one was ALREADY held; an empty slot wrote a
  // connection row instead — the store nothing reads.
  assert.deepEqual(S.projectKeySlot('openai', { key_tails: {} }, null),
    { vendor: 'openai', held: false, orphan: null })
  assert.deepEqual(S.projectKeySlot('gemini', { key_tails: { google: 'AIza…abcd' } }, null),
    { vendor: 'google', held: true, orphan: null })
  // The status failed to load: the write still goes to the one store.
  assert.equal(S.projectKeySlot('openai', null, null).vendor, 'openai')
  // R635: a workspace or team key acts for the project (`provider_keys_set`) but is not its own.
  assert.equal(S.projectKeySlot('openai', { provider_keys_set: ['openai'], key_tails: {} }, null).held, false)
  for (const key of ['github', 'anthropic', 'slack']) assert.equal(S.projectKeySlot(key, {}, null), null, key)
})

test('a row an older build wrote is not a saved key: the slot is empty and says why', () => {
  const orphan = { id: 7, integration: 'openai', state: 'stored', public_config: {}, secret_keys: ['api_key'] }
  const slot = S.projectKeySlot('openai', { key_tails: {} }, orphan)
  assert.equal(slot.held, false)
  assert.equal(slot.orphan, orphan)
  // The state is read off the project key alone — never off the row.
  assert.equal(S.recordState(null, S.legacyFor('openai', { key_tails: {} }, false)), 'unset')
  assert.match(S.orphanKeyNote(slot), /again/)
  // Held on the project: the leftover row has nothing to say.
  assert.equal(S.orphanKeyNote(S.projectKeySlot('openai', { key_tails: { openai: 'sk-…abcd' } }, orphan)), '')
  assert.equal(S.orphanKeyNote(S.projectKeySlot('openai', { key_tails: {} }, null)), '')
})

test('the Integrations shell saves and removes those two slots through provider_keys', () => {
  const src = read('../src/pages/DevToolsPage/IntegrationsTab/index.tsx')
  assert.match(src, /projectKeySlot\(/, 'the shell no longer asks the leaf which store a slot writes')
  assert.doesNotMatch(src, /\?\.stored \? PROJECT_KEY_VENDOR/, 'the project key is the store only when already held')
  assert.match(src, /putCredentials\(projectId, \{ provider_keys: \{ \[\w+\.vendor\]: key \} \}\)/)
  assert.match(src, /putCredentials\(projectId, \{ provider_keys: \{ \[\w+\.vendor\]: '' \} \}\)/)
})

test('a slot with no vendor check does not promise one on its button', () => {
  const entries = read('../src/pages/DevToolsPage/IntegrationsTab/catalog/entries.ts')
  for (const id of ['openai', 'gemini']) {
    assert.match(entries, new RegExp(`id: '${id}'[^}]*noCheck: true`), `${id} still promises a check`)
  }
  const form = read('../src/pages/DevToolsPage/IntegrationsTab/InstallForm.tsx')
  assert.match(form, /entry\.noCheck \? 'Save' : 'Save and check'/)
})

// ── 2. nothing connected is an answer ───────────────────────────────────────────────

test('not loaded is "do not filter"; loaded with nothing connected is an empty list', () => {
  assert.equal(P.connectedProvidersFrom(null), undefined)
  assert.equal(P.connectedProvidersFrom(undefined), undefined)
  assert.deepEqual(P.connectedProvidersFrom({ anthropic_set: false, provider_keys_set: [] }), [])
  assert.deepEqual(P.connectedProvidersFrom({ anthropic_set: false }), [])
})

test('each credential connects its own vendor, and only that one', () => {
  const of = s => P.connectedProvidersFrom({ anthropic_set: false, ...s }).sort()
  assert.deepEqual(of({ provider_keys_set: ['openai'] }), ['openai'])
  assert.deepEqual(of({ provider_keys_set: ['google', 'openai'] }), ['google', 'openai'])
  assert.deepEqual(of({ anthropic_set: true }), ['anthropic'])
  assert.deepEqual(of({ subscription_set: true }), ['anthropic'])
  // No deployment key makes Claude runnable on a project that holds nothing (R577): an old
  // server's field is ignored.
  assert.deepEqual(of({ platform_anthropic: true }), [])
  // The project's own server counts once it tested ready.
  assert.deepEqual(of({ endpoint_ready: true }), ['endpoint'])
})

test('with nothing connected every vendor row is blocked, with its own reason', () => {
  const blocked = m => P.blockedBy(m, { connectedProviders: [] })
  assert.equal(blocked(SONNET), 'Needs your Anthropic connection')
  assert.equal(blocked(SOL), 'Needs your OpenAI connection')
  assert.equal(blocked(FLASH), 'Needs your Google connection')
  assert.equal(P.nothingConnected([SONNET, SOL, FLASH], []), true)
  // A project's own server is a row that only exists because it is connected.
  const own = row('endpoint/x', 'endpoint', 'endpoint')
  assert.equal(blocked(own), null)
  assert.equal(P.nothingConnected([SONNET, own], []), false)
  assert.equal(P.nothingConnected([SONNET, SOL], ['openai']), false)
})

test('a surface that passes no list filters nothing; one still loading offers nothing', () => {
  assert.equal(P.blockedBy(SOL, {}), null)
  assert.equal(P.nothingConnected([SOL], undefined), false)
  // null = asked, not answered yet: no row is pickable and none is accused either.
  assert.equal(P.connectionsLoading(null), true)
  assert.equal(P.connectionsLoading(undefined), false)
  assert.equal(P.connectionsLoading([]), false)
})

test('adding the key in Integrations enables the GPT rows and nothing else', () => {
  const before = P.connectedProvidersFrom({ anthropic_set: false, provider_keys_set: [] })
  const after = P.connectedProvidersFrom({ anthropic_set: false, provider_keys_set: ['openai'] })
  assert.equal(P.blockedBy(SOL, { connectedProviders: before }), 'Needs your OpenAI connection')
  assert.equal(P.blockedBy(SOL, { connectedProviders: after }), null)
  assert.equal(P.blockedBy(SONNET, { connectedProviders: after }), 'Needs your Anthropic connection')
})

test('chat starts on "not answered yet" and a failed read stops filtering', () => {
  const state = read('../src/pages/DevToolsPage/ChatTab/modelState.ts')
  assert.match(state, /setConnectedProviders\(null\)/, 'a project switch must not flash enabled rows')
  assert.match(state, /\.catch\(\(\) => \{ if \(active\) setConnectedProviders\(undefined\) \}\)/)
  assert.match(read('../src/pages/DevToolsPage/ChatTab/chatState.ts'),
    /useState<string\[\] \| null \| undefined>\(null\)/)
})

// ── 3. an effort dial only where the effort is applied ──────────────────────────────

test('a row whose runtime applies no effort here has no ladder to arm', () => {
  const served = ['claude', 'endpoint']
  assert.deepEqual(P.ladderFor(SONNET, { effortRuntimes: served }), SONNET.reasoning_levels)
  assert.deepEqual(P.ladderFor(SOL, { effortRuntimes: served }), [])
  assert.equal(P.armedEffort(SOL, P.ladderFor(SOL, { effortRuntimes: served }), 'low'), undefined)
  // A server that does not say (older backend), or a surface with no such limit: every ladder.
  assert.deepEqual(P.ladderFor(SOL, {}), SOL.reasoning_levels)
  // A surface that delivers no effort at all still wins.
  assert.deepEqual(P.ladderFor(SONNET, { hideThinking: true, effortRuntimes: served }), [])
})

test('chat feeds the picker and the send the runtimes the server says apply an effort', () => {
  const state = read('../src/pages/DevToolsPage/ChatTab/modelState.ts')
  assert.match(state, /d\.chat_effort_runtimes/)
  assert.match(read('../src/services/devtoolsService/modelTypes.ts'), /chat_effort_runtimes\?: string\[\]/)
  const schemas = '../../../services/backend/devtools/schemas/'
  const declared = readdirSync(join(here, schemas)).filter(f => f.endsWith('.py'))
    .filter(f => /^ {4}chat_effort_runtimes: list\[str\]$/m.test(read(schemas + f)))
  assert.equal(declared.length, 1, `schemas declaring chat_effort_runtimes: ${declared}`)
  // The send gate is the picker's derivation, so an effort the dial never drew never rides.
  assert.match(read('../src/pages/DevToolsPage/ChatTab/sendPipeline.ts'), /ladderFor\(sentRow, \{ effortRuntimes/)
})

// ── 4. the effort belongs to the model it was set on ────────────────────────────────

test('switching rows arms the new model at its own default, not the last one’s level', () => {
  const levels = m => P.ladderFor(m, {})
  // Sonnet (default high) picked after GPT sat on medium: high, not medium.
  assert.equal(P.pickedEffort(SONNET, levels(SONNET), {}), 'high')
  assert.equal(P.pickedEffort(SOL, levels(SOL), {}), 'medium')
  // …unless the person set a level FOR THAT MODEL earlier.
  assert.equal(P.pickedEffort(SONNET, levels(SONNET), { sonnet: 'low' }), 'low')
  assert.equal(P.pickedEffort(SONNET, levels(SONNET), { sol: 'low' }), 'high')
  // A remembered level that is no longer on the ladder falls back to the default.
  assert.equal(P.pickedEffort(SONNET, levels(SONNET), { sonnet: 'none' }), 'high')
  assert.equal(P.pickedEffort(FLASH, levels(FLASH), {}), undefined)
  const picker = read('../src/components/ModelPicker/index.tsx')
  assert.doesNotMatch(picker, /armedEffort\(m, next, effort\)/, 'pick() still carries the last model’s effort')
})

// ── the notes and sentences that had gone stale ─────────────────────────────────────

test('a chat turn claims no CLI it did not run', () => {
  // Chat runs GPT and Gemini over HTTP; the "Codex reports…" line
  // described CLIs no chat turn drives.
  const trace = read('../src/pages/DevToolsPage/ChatTab/TurnTrace.tsx')
  assert.doesNotMatch(trace, /Codex reports/)
})

test('a server without tools still chats, and the note says so', () => {
  assert.doesNotMatch(P.NO_TOOLS_NOTE, /chats and steps/)
  assert.match(P.NO_TOOLS_NOTE, /[Cc]hat still answers/)
  assert.match(P.NO_TOOLS_NOTE, /LiteLLM/)
  // A Chat-Completions-only server connects (`serverprobe._serves` tries that route second).
  assert.doesNotMatch(read('../src/components/ConnectProvider/server/ConnectForm.tsx'), /OpenAI-only server/)
})

test('a key nobody validates is not "validated on create"', () => {
  const src = read('../src/components/ProviderConnections/providers.ts')
  assert.match(src, /anthropic: 'Key added — validated on create'/)
  assert.doesNotMatch(src, /^ {2}token: 'Key added — validated on create'/m)
})

test('the picker with no connect flow points at Integrations, where a key can be added', () => {
  assert.doesNotMatch(read('../src/components/ModelPicker/index.tsx'), /Settings → Credentials/)
})

test('disconnecting a server asks first', () => {
  const src = read('../src/components/ConnectProvider/server/ConnectedServer.tsx')
  assert.match(src, /confirming/, 'Disconnect removes the server and its key on one click')
  assert.match(src, /onClick=\{\(\) => setConfirming\(true\)\}/)
})
