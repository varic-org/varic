/**
 * A project signed in to ChatGPT, with no OpenAI key, runs OpenAI's models: the picker offers them
 * instead of "Needs your OpenAI connection". The server counts the sign-in as OpenAI's login
 * (`credresolve.held_providers`); the picker reads the same status.
 *
 * Run: npm test -w apps/frontend
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { loadTs } from '../test-support/ts_bundle.mjs'

const P = await loadTs('../src/components/ModelPicker/catalog.ts')
const row = (id, provider, runtime) => ({ id, name: id, provider, runtime, capabilities: [] })
const LUNA = row('luna', 'openai', 'codex')

test('a ChatGPT sign-in alone connects OpenAI', () => {
  const status = { anthropic_set: false, provider_keys_set: [], subscription_set: false, chatgpt_account: 'me@x.com' }
  const connected = P.connectedProvidersFrom(status)
  assert.deepEqual(connected, ['openai'])
  assert.equal(P.blockedBy(LUNA, { connectedProviders: connected, runnableRuntimes: ['codex'] }), null)
})

test('no sign-in and no key: OpenAI still needs connecting', () => {
  const connected = P.connectedProvidersFrom({ anthropic_set: false, provider_keys_set: [], chatgpt_account: '' })
  assert.match(P.blockedBy(LUNA, { connectedProviders: connected, runnableRuntimes: ['codex'] }), /Needs your OpenAI connection/)
})
