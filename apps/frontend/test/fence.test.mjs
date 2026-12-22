/**
 * The fence layer must REMOVE a metadata fence and change nothing else: blank-line runs
 * inside the answer's own code blocks are load-bearing and stay as written.
 *
 * Loaded through `chat_family.mjs`, which compiles the whole ChatTab pure-TS DIRECTORY and
 * merges its namespaces, so this keeps reading the fence layer wherever it lives.
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import family from '../test-support/chat_family.mjs'

const { transcriptBody, decodeQuestionsFence, summaryText } = family

const ASK = '{"questions":[{"id":"q1","text":"Which one?","options":[{"id":"a","label":"A"},{"id":"b","label":"B"}]}]}'
const FENCE = '```varic-questions\n' + ASK + '\n```'
const CODE = '```python\na = 1\n\n\n\nb = 2\n```'

test('the fence goes and leaves no double gap behind it', () => {
  const body = transcriptBody(`intro\n\n${FENCE}\n\n# Title\n\ntext\n`)
  assert.ok(!body.includes('varic-questions'), 'the fence survived')
  assert.ok(!body.includes('\n\n\n'), 'a double gap was left where the fence was')
})

test('blank-line runs inside a code block are NOT reformatted', () => {
  const body = transcriptBody(`${FENCE}\n\n# Title\n\n${CODE}\n`)
  assert.ok(body.includes('a = 1\n\n\n\nb = 2'),
    'the renderer rewrote the model\'s own code block')
})

test('a message with no fence keeps its content (trimmed, like the server)', () => {
  const doc = `# Title\n\ntext\n\n\n\nmore\n`
  // Trimmed, not untouched. The CONTENT must be unchanged — blank-line runs included.
  assert.equal(transcriptBody(doc), doc.trim(), 'a fenceless message was rewritten anyway')
  assert.ok(transcriptBody(doc).includes('text\n\n\n\nmore'), 'the body was reformatted')
})

test('the fence still decodes (the strip did not eat the metadata)', () => {
  const got = decodeQuestionsFence(`body\n\n${FENCE}\n`)
  assert.equal(got.questions[0].text, 'Which one?')
})

// The chat list labels a chat with this.
test('a summary never shows a rendered block as raw text', () => {
  assert.equal(summaryText('```chart\n{"type": "pie", "title": "Share"'), 'Chart', 'a chart cut mid-fence by the server')
  assert.equal(summaryText('Here is the split.\n\n```chart\n{"type":"pie"}\n```'), 'Here is the split.')
  assert.equal(summaryText(FENCE), 'Questions')
  assert.equal(summaryText(`One thing first.\n\n${FENCE}`), 'One thing first.')
  assert.equal(summaryText('See the chart  below\nplease'), 'See the chart below please', 'prose that says chart is prose')
  assert.equal(summaryText('```python\nprint(1)\n```'), '```python print(1) ```', 'an ordinary code block is not a rendered one')
  assert.equal(summaryText(''), '')
})
