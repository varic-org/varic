// Run: node --test apps/frontend/test/chat_cost_unpriced.test.mjs
// The composer's "Cost" beside the Model button. A turn the server put no price on (a gateway's
// model, the user's own server) was summed as nothing and shown as `$0.00`: a figure nobody was
// charged. An unpriced turn shows no dollar figure, and a sum that leaves some out says so.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import family from '../test-support/chat_family.mjs'

const { convCost, unpricedTurns, formatCost } = family
const turn = (cost_usd, tokens = 12, model_used = 'openrouter/openai/gpt-4o-mini') => ({ role: 'assistant', content: 'x', cost_usd, tokens_input: tokens, tokens_output: tokens, model_used })

test('a model turn with tokens and no price is unpriced; a priced one, a user’s and an unmetered row are not', () => {
  assert.equal(unpricedTurns([turn(null), turn(undefined), turn(0.01), turn('0.02'), turn(0)], ['openrouter']), 2)
  assert.equal(unpricedTurns([{ role: 'user', content: 'hi' }, { role: 'assistant', content: 'draft' }, { role: 'error', content: 'x', tokens_input: 3 }], ['openrouter']), 0)
})

test('every turn unpriced: no dollar figure at all', () => {
  assert.deepEqual(convCost({ cost: 0, unpriced: 2 }), { label: '—', note: '2 unpriced, not counted' })
  assert.doesNotMatch(convCost({ cost: 0, unpriced: 1 }).label, /\$/)
})

test('priced and unpriced turns together: the priced sum, marked as not the whole cost', () => {
  const c = convCost({ cost: 0.0123, unpriced: 1 })
  assert.equal(c.label, `${formatCost(0.0123)} + unpriced`)
  assert.equal(c.note, '1 unpriced, not counted')
})

test('every turn priced: the sum as before, a free one included', () => {
  assert.deepEqual(convCost({ cost: 0.5 }), { label: '$0.500', note: '' })
  assert.deepEqual(convCost({ cost: 0, unpriced: 0 }), { label: '$0.00', note: '' })
})

test('the composer draws that label, counted over the messages in view, and a message’s own line shows a price only when it has one', () => {
  const src = f => readFileSync(new URL(`../src/pages/DevToolsPage/ChatTab/${f}`, import.meta.url), 'utf8')
  assert.match(src('composerModeRow.tsx'), /\{convCost\(convStats\)\.label\}/)
  assert.doesNotMatch(src('composerModeRow.tsx'), /formatCost|'\$0\.00'/)
  assert.match(src('shell.tsx'), /convStats=\{\{ \.\.\.convStats, unpriced: unpricedTurns\(displayMessages, ID_NAMESPACES\) \}\}/)
  assert.match(src('MessageBubble.tsx'), /msg\.cost_usd != null \? formatCost\(msg\.cost_usd\) : null/)
})

test('only a gateway turn is unpriced by design: any other model with no price reads $0.00 as before', () => {
  assert.equal(unpricedTurns([turn(null, 12, 'claude-sonnet-5'), turn(null, 12, 'endpoint/qwen'), turn(null, 12, null)], ['openrouter']), 0)
  assert.equal(convCost({ cost: null, tokens: 8062 }).label, '$0.00')
  assert.equal(convCost({ cost: 0, tokens: 8062, unpriced: 0 }).label, '$0.00')
  assert.equal(convCost({ cost: null, unpriced: 2, tokens: 9 }).label, '—')
})
