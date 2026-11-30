// Retry on a brand-new chat whose first turn failed posts into THAT conversation (R137).
//
// The server stores the person's message before the model call, so a failed first turn still
// made a conversation. Its error frame names it; the transport hands that id on before the
// error, so the buffer re-keys and the ChatTab adopts it (the same path the desktop's early
// conversation frame takes), and Retry sends `conversation_id` instead of starting a second
// chat. This runs the REAL `streamingApi.ts` against a stub fetch.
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
const outDir = mkdtempSync(join(tmpdir(), 'chat-retry-'))
const SRC = join(here, '../src/services/devtoolsService')
const ts = f => transformSync(readFileSync(join(SRC, f), 'utf8'), { loader: 'ts', format: 'esm' }).code

writeFileSync(join(outDir, 'axios_stub.mjs'), 'export default {}\nexport const csrfHeaders = () => ({})\n')
writeFileSync(join(outDir, 'apiError_stub.mjs'), 'export async function responseDetail(_r, fb) { return fb }\n')
writeFileSync(join(outDir, 'chatTypes.mjs'), ts('chatTypes.ts'))
writeFileSync(join(outDir, 'clientId.mjs'), transformSync(readFileSync(join(here, '../src/utils/clientId.ts'), 'utf8'), { loader: 'ts', format: 'esm' }).code)
writeFileSync(join(outDir, 'streamingApi.mjs'), ts('streamingApi.ts')
  .replace(/(['"])\.\.\/axios\1/, "'./axios_stub.mjs'")
  .replace(/(['"])\.\.\/\.\.\/utils\/clientId\1/, "'./clientId.mjs'")
  .replace(/(['"])\.\.\/\.\.\/utils\/apiError\1/, "'./apiError_stub.mjs'")
  .replace(/(['"])\.\/chatTypes\1/, "'./chatTypes.mjs'"))
globalThis.window = { __VARIC_API_BASE__: 'http://x' }
const { streamingApi } = await import(join(outDir, 'streamingApi.mjs'))

function turn(frames, response) {
  globalThis.fetch = async () => response ?? new Response(frames.map(f => `data: ${JSON.stringify(f)}\n\n`).join(''))
  return new Promise(resolve => {
    const seen = []
    streamingApi.streamChatMessage(null, 'what does add do?', 1, () => {}, () => {},
      () => { seen.push('done'); resolve(seen) },
      e => { seen.push(`error:${e}`); resolve(seen) },
      '', null, [], undefined, undefined, false, undefined, undefined,
      id => seen.push(`conversation:${id}`))
  })
}

test('a failed first turn names its conversation before the error', async () => {
  assert.deepEqual(await turn([{ error: 'upstream overloaded', conversation_id: 'c-1' }]),
    ['conversation:c-1', 'error:upstream overloaded'])
})

test('an error frame with no conversation is still just an error', async () => {
  assert.deepEqual(await turn([{ error: 'Request failed.' }]), ['error:Request failed.'])
})

// Refused before streaming (e.g. both subscription turns taken): the 429 body names the
// conversation the first turn made, and the transport adopts it the same way.
test('a first turn refused before the stream names its conversation before the error', async () => {
  const res = new Response(JSON.stringify({ detail: 'busy', conversation_id: 'c-2' }), { status: 429 })
  assert.deepEqual(await turn([], res), ['conversation:c-2', 'error:Request failed. Please try again.'])
})

test('a pre-stream refusal with no conversation is still just an error', async () => {
  const res = new Response(JSON.stringify({ detail: 'nope' }), { status: 409 })
  assert.deepEqual(await turn([], res), ['error:Request failed. Please try again.'])
})
