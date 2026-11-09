/**
 * The fence layer must REMOVE a metadata fence and change nothing else.
 *
 * `stripFence` closed the gap the fence left with a global `.replace(/\n{3,}/g, '\n\n')`,
 * which rewrote blank-line runs ANYWHERE in the message — including inside the answer's own
 * fenced code blocks, where blank lines can be load-bearing. Reported on PR #451, alongside
 * the identical bug in the server twin (`plans_core.plan_body`): the server half was fixed
 * first, and this one was missed, which is the whole reason this file exists.
 *
 * Loaded through `chat_family.mjs`, which compiles the whole ChatTab pure-TS DIRECTORY and
 * merges its namespaces. Reading `helpers.ts` alone was the older shape, and it would keep
 * passing on the day the fence layer moves next door.
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import family from '../test-support/chat_family.mjs'

const { stripPlanFence, decodePlanFence, summaryText } = family

const FENCE = '```varic-plan\n{"title":"T","cited_files":[]}\n```'
const CODE = '```python\na = 1\n\n\n\nb = 2\n```'

test('the fence goes and leaves no double gap behind it', () => {
  const body = stripPlanFence(`intro\n\n${FENCE}\n\n# Title\n\ntext\n`)
  assert.ok(!body.includes('varic-plan'), 'the fence survived')
  assert.ok(!body.includes('\n\n\n'), 'a double gap was left where the fence was')
})

test('blank-line runs inside a code block are NOT reformatted', () => {
  const body = stripPlanFence(`${FENCE}\n\n# Title\n\n${CODE}\n`)
  assert.ok(body.includes('a = 1\n\n\n\nb = 2'),
    'the renderer rewrote the model\'s own code block')
})

test('a message with no fence keeps its content (trimmed, like the server)', () => {
  const doc = `# Title\n\ntext\n\n\n\nmore\n`
  // Trimmed, not untouched: the server's `plan_body` always trims, and a lone trailing
  // newline was one of the eight disagreements the cross-language corpus found
  // (services/plans_core/fence_corpus.json). The CONTENT must be unchanged — blank-line
  // runs inside it included, which is what this test is really guarding.
  assert.equal(stripPlanFence(doc), doc.trim(), 'a fenceless message was rewritten anyway')
  assert.ok(stripPlanFence(doc).includes('text\n\n\n\nmore'), 'the body was reformatted')
})

test('the fence still decodes (the strip did not eat the metadata)', () => {
  const got = decodePlanFence(`${FENCE}\n\nbody\n`)
  assert.equal(got.title, 'T')
})

// The chat list, the room bar's chat pill and the Home card all label a chat with this.
test('a summary never shows a rendered block as raw text', () => {
  assert.equal(summaryText('```chart\n{"type": "pie", "title": "Share"'), 'Chart', 'a chart cut mid-fence by the server')
  assert.equal(summaryText('Here is the split.\n\n```chart\n{"type":"pie"}\n```'), 'Here is the split.')
  assert.equal(summaryText(FENCE), 'Plan')
  assert.equal(summaryText(`Here is the plan.\n\n${FENCE}`), 'Here is the plan.')
  assert.equal(summaryText('See the chart  below\nplease'), 'See the chart below please', 'prose that says chart is prose')
  assert.equal(summaryText('```python\nprint(1)\n```'), '```python print(1) ```', 'an ordinary code block is not a rendered one')
  assert.equal(summaryText(''), '')
})
