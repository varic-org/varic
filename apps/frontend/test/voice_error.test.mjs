// What the mic says when a transcription pass fails (src/utils/voiceError.ts). The case this
// pins: a server that answers 503 with a sentence — speech-to-text is not installed in the
// desktop app's backend — has that sentence SHOWN, at once, rather than a generic retry line
// or silence until the recording stops.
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
const out = mkdtempSync(join(tmpdir(), 'voice-error-test-'))
const file = join(out, 'voiceError.mjs')
writeFileSync(file, transformSync(readFileSync(join(here, '../src/utils/voiceError.ts'), 'utf8'), { loader: 'ts', format: 'esm' }).code)
const { voiceErrorText, voiceGivesUp } = await import(file)

const failed = (status, data) => ({ response: { status, data } })
const NOT_INSTALLED = 'Voice input is not installed in this copy of Varic.'

test('a 503 with a sentence shows that sentence, mid-recording too', () => {
  assert.equal(voiceErrorText(failed(503, { detail: NOT_INSTALLED }), false, true), NOT_INSTALLED)
  assert.equal(voiceErrorText(failed(503, { detail: NOT_INSTALLED }), true, true), NOT_INSTALLED)
})

test('a 503 with no sentence is a blip mid-recording and the generic line on stop', () => {
  assert.equal(voiceErrorText(failed(503, {}), false, true), null)
  assert.equal(voiceErrorText(failed(503, '<html>'), true, false), 'Could not transcribe audio. Please try again.')
})

test('another server error stays quiet until the final pass', () => {
  assert.equal(voiceErrorText(failed(500, { detail: 'Transcription failed' }), false, false), null)
  assert.equal(voiceErrorText(failed(500, { detail: 'Transcription failed' }), true, false), 'Could not transcribe audio. Please try again.')
})

test('signed out is said at once', () => {
  assert.equal(voiceErrorText(failed(401, {}), false, false), 'Please sign in to use voice transcription.')
})

test('no response: the internet on the web, the app itself on this computer', () => {
  assert.equal(voiceErrorText(new Error('Network Error'), false, false), 'Lost connection — voice transcription needs internet.')
  assert.equal(voiceErrorText(new Error('Network Error'), false, true), 'Could not reach Varic on this computer. Try again.')
})

test('only a 503 with a sentence ends the recording — a blip is retried', () => {
  assert.equal(voiceGivesUp(failed(503, { detail: NOT_INSTALLED })), true)
  assert.equal(voiceGivesUp(failed(503, {})), false)
  assert.equal(voiceGivesUp(failed(503, { detail: '  ' })), false)
  assert.equal(voiceGivesUp(failed(500, { detail: 'Transcription failed' })), false)
  assert.equal(voiceGivesUp(null), false)
})
