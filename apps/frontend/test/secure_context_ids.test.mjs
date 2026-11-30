// A trial server serves plain http on its IP, which is NOT a secure context: the browser then
// leaves `crypto.randomUUID` undefined. The app's client-side ids (a chat turn's key, a pending
// attachment's id) come from utils/clientId.ts, which falls back to a v4 UUID built from
// `crypto.getRandomValues` — so the chat sends on http too (first stranger install, 2026-11-30).
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync, statSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
import { webcrypto } from 'node:crypto'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = join(mkdtempSync(join(tmpdir(), 'client-id-test-')), 'clientId.mjs')
writeFileSync(out, transformSync(readFileSync(join(here, '../src/utils/clientId.ts'), 'utf8'), { loader: 'ts', format: 'esm' }).code)
const { randomUUID } = await import(out)

const V4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/

const withCrypto = (c, fn) => {
  const desc = Object.getOwnPropertyDescriptor(globalThis, 'crypto')
  Object.defineProperty(globalThis, 'crypto', { value: c, configurable: true, writable: true })
  try { return fn() } finally { Object.defineProperty(globalThis, 'crypto', desc) }
}

test('an insecure context (no crypto.randomUUID) still gets a v4 uuid, from getRandomValues', () => {
  const insecure = { getRandomValues: (b) => webcrypto.getRandomValues(b) }
  const ids = withCrypto(insecure, () => Array.from({ length: 50 }, () => randomUUID()))
  for (const id of ids) assert.match(id, V4)
  assert.equal(new Set(ids).size, ids.length, 'never the same id twice')
})

test('a secure context uses the native crypto.randomUUID', () => {
  const native = { randomUUID: () => 'native-says-so', getRandomValues: () => { throw new Error('not used') } }
  assert.equal(withCrypto(native, () => randomUUID()), 'native-says-so')
})

test('nothing under src/ calls crypto.randomUUID directly any more', () => {
  const src = join(here, '../src')
  const offenders = []
  const walk = (d) => {
    for (const name of readdirSync(d)) {
      const p = join(d, name)
      if (statSync(p).isDirectory()) walk(p)
      else if (/\.(ts|tsx)$/.test(name) && !p.endsWith(join('utils', 'clientId.ts')) && /crypto\.randomUUID\(/.test(readFileSync(p, 'utf8'))) offenders.push(p.slice(src.length + 1))
    }
  }
  walk(src)
  assert.deepEqual(offenders, [])
})

test('the chat turn key and the attachment id come from the helper', () => {
  const stream = readFileSync(join(here, '../src/services/devtoolsService/streamingApi.ts'), 'utf8')
  assert.match(stream, /import \{ randomUUID \} from '\.\.\/\.\.\/utils\/clientId'/)
  assert.match(stream, /const turnKey = randomUUID\(\)/)
  // attachments.ts is an import-free leaf the tests execute as is: the id comes in from the
  // one seam that builds attachments.
  const attachments = readFileSync(join(here, '../src/pages/DevToolsPage/ChatTab/attachments.ts'), 'utf8')
  assert.match(attachments, /export async function buildPendingAttachment\(file: File, id: string\)/)
  assert.doesNotMatch(attachments, /^import (?!type)/m, 'stays import-free')
  const pipeline = readFileSync(join(here, '../src/pages/DevToolsPage/ChatTab/sendPipeline.ts'), 'utf8')
  assert.match(pipeline, /import \{ randomUUID \} from '\.\.\/\.\.\/\.\.\/utils\/clientId'/)
  assert.match(pipeline, /buildPendingAttachment\(f, randomUUID\(\)\)/)
})
