// The connect page says "connected" only when the EXTENSION said so (R245). This pins the
// two pure pieces the page is built on: the gate that decides whether a window message is
// the extension's ack, and the memo that makes one attempt mint exactly one token under
// React.StrictMode. The React half (ExtensionConnectPage) has no harness here and is
// covered by hand — docs/private/EXTENSION_HANDOFF_PLAN.md task 9.
//
// Pure-logic tests in the frontend's `node --test test/` convention (see open_in_app.test.mjs):
// esbuild strips the types and node's built-in runner executes.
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
const out = mkdtempSync(join(tmpdir(), 'extension-connect-test-'))

const load = async (src, name) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(readFileSync(join(here, src), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const { isExtensionAck, mintFor } = await load('../src/utils/extensionConnect.ts', 'extensionConnect.mjs')

const win = {}
const page = { window: win, origin: 'https://app.test' }
const ack = { source: win, origin: 'https://app.test', data: { source: 'varic-extension-connected', account: 'd@x.com' } }

test('the ack is the content script posting back to this window on this origin', () => {
  assert.equal(isExtensionAck(ack, page), true)
})

test('a message from a frame, another origin, or with any other shape is not the ack', () => {
  assert.equal(isExtensionAck({ ...ack, source: {} }, page), false)
  assert.equal(isExtensionAck({ ...ack, origin: 'https://evil.test' }, page), false)
  // The page's own outgoing token message — one character off, and exactly the shape a
  // sloppy startsWith would have accepted.
  assert.equal(isExtensionAck({ ...ack, data: { source: 'varic-extension-connect', token: 't' } }, page), false)
  assert.equal(isExtensionAck({ ...ack, data: null }, page), false)
  assert.equal(isExtensionAck({ ...ack, data: 'varic-extension-connected' }, page), false)
})

test('one key mints once, however many times StrictMode asks', async () => {
  let calls = 0
  const mint = () => { calls++; return Promise.resolve({ token: 't1' }) }
  const first = mintFor('m:1', mint)
  assert.equal(mintFor('m:1', mint), first)
  assert.equal(calls, 1)
  assert.deepEqual(await first, { token: 't1' })
})

test('a new attempt on the same mount mints again — Try again must produce a fresh token', async () => {
  let calls = 0
  const mint = () => { calls++; return Promise.resolve({ token: `t${calls}` }) }
  mintFor('m:2', mint)
  assert.deepEqual(await mintFor('m:3', mint), { token: 't2' })
  assert.equal(calls, 2)
})

test('two different keys mint twice — a real remount never inherits another session\'s token', async () => {
  // The page keys by `${mountKey}:${attempt}`: same attempt number, different mount, so a
  // navigate-away-and-back within the SPA must NOT be handed the promise the last mount made.
  let calls = 0
  const mint = () => { calls++; return Promise.resolve({ token: `t${calls}` }) }
  const first = mintFor('mount-a:1', mint)
  const second = mintFor('mount-b:1', mint)
  assert.notEqual(first, second)
  assert.equal(calls, 2)
  assert.deepEqual(await first, { token: 't1' })
  assert.deepEqual(await second, { token: 't2' })
})

test('a rejected mint is kept for its key, so both StrictMode runs report the same failure', async () => {
  let calls = 0
  const mint = () => { calls++; return Promise.reject(new Error('409')) }
  const first = mintFor('m:4', mint)
  assert.equal(mintFor('m:4', mint), first)
  assert.equal(calls, 1)
  await assert.rejects(first, /409/)
})
