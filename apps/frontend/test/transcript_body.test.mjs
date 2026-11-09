/**
 * `transcriptBody` — the ONE strip every assistant render path in ChatTab calls.
 *
 * WHY THIS FILE EXISTS. `transcriptBody` was introduced to end a defect that had recurred
 * five times: six render branches, each with its own hand-written strip list, and every fix
 * landing on whichever branch a reviewer happened to name. The function's whole claim is
 * "a new tag is added in ONE place and cannot be forgotten".
 *
 * It shipped with no test at all. Two independent adversarial passes ran the same six
 * mutations — delete a tag from the loop, empty the loop entirely, remove the fast-path
 * guard — and the suite stayed green through every one. A guard nothing guards is the exact
 * shape this branch keeps rediscovering, so it is pinned here, including the enumeration
 * test that makes a FIFTH tag fail until it is added to the loop.
 *
 * The three-outcome rule is pinned too (text / metadata-only / genuinely empty), because
 * collapsing it into two is how the fix for the raw-JSON bug became the vanished-turn bug.
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import family from '../test-support/chat_family.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const H = family
const { transcriptBody, FENCE_ONLY_NOTE } = H

const fence = (tag, body) => '```' + tag + '\n' + body + '\n```'

// EVERY TAG, DERIVED FROM THE FAMILY'S OWN EXPORTS. Adding a fifth tag anywhere in the
// ChatTab pure-TS directory without adding it to transcriptBody's loop fails here — which
// is the property the function was created to have and did not. The discovery reads the
// whole directory, so moving the tags into a sibling does not silently empty the list.
const ALL_TAGS = Object.entries(H)
  .filter(([k, v]) => k.endsWith('_TAG') && typeof v === 'string')
  .map(([, v]) => v)

test('the tag list is discovered, not hardcoded', () => {
  // Guard the guard: an empty list would make the loop below pass vacuously.
  assert.ok(ALL_TAGS.length >= 4, `only found ${ALL_TAGS.length} tags`)
})

for (const tag of ALL_TAGS) {
  test(`strips a well-formed ${tag} fence`, () => {
    const body = transcriptBody(`Prose.\n\n${fence(tag, '{"a": 1}')}`)
    assert.equal(body, 'Prose.')
  })

  test(`strips a MALFORMED ${tag} fence`, () => {
    // The ungating change: a block whose info string names OUR tag is not text we failed
    // to understand — we know what it is and failed only to read its payload. Reverting
    // any stripper to its old decode-gated form must fail here.
    const body = transcriptBody(`Prose.\n\n${fence(tag, '{ NOT JSON')}`)
    assert.equal(body, 'Prose.', `a malformed ${tag} block was left in the transcript`)
  })
}

test('a fence carrying a DIFFERENT tag is left alone', () => {
  // The concern the ungating deliberately preserves: text that is not ours stays visible,
  // including a tag ours is a prefix of.
  const doc = `Prose.\n\n${fence('varic-plannotations', '{"title": "T"}')}`
  assert.equal(transcriptBody(doc), doc.trim())
  const py = `Prose.\n\n${fence('python', 'a = 1')}`
  assert.equal(transcriptBody(py), py.trim())
})

test('two different fences in one message are BOTH removed', () => {
  // The both-fences turn is the case the reload fallthrough actually catches, and the one
  // a per-branch strip list kept getting half-right.
  const doc = `Prose.\n\n${fence('varic-plan', '{"title": "T"}')}\n\n${fence('varic-review', '{"findings": 0}')}`
  assert.equal(transcriptBody(doc), 'Prose.')
})

// ─── the three outcomes ───────────────────────────────────────────────────────

test('outcome 1: surviving text is returned', () => {
  assert.equal(transcriptBody('Just an answer.'), 'Just an answer.')
})

test('outcome 2: a metadata-ONLY message strips to empty, and the caller has a marker', () => {
  // `transcriptBody` never invents text — it returns ''. The marker is the CALLER's third
  // outcome, and it must exist and be non-empty, because returning '' and rendering
  // nothing is what made a refused-plan turn vanish from the transcript entirely.
  assert.equal(transcriptBody(fence('varic-plan', '{"title": "T"}')), '')
  assert.ok(FENCE_ONLY_NOTE && FENCE_ONLY_NOTE.trim().length > 0)
  assert.ok(!FENCE_ONLY_NOTE.includes('varic-'), 'the marker must not leak the fence tag')
})

test('outcome 3: genuinely empty input stays empty', () => {
  for (const v of ['', '   ', null, undefined]) {
    assert.equal(transcriptBody(v), '', `${JSON.stringify(v)} should strip to ''`)
  }
})

test('trims identically whether or not one of our tags is present', () => {
  // The fast-path `return out` used to skip the trim that stripFence applies, so the same
  // string was normalised or not depending on an unrelated tag being in the message.
  assert.equal(transcriptBody('  hi  \n\n'), 'hi')
  assert.equal(transcriptBody(`  hi  \n\n${fence('varic-plan', '{"title": "T"}')}`), 'hi')
})

// ─── the user's message is not a transcript body ──────────────────────────────

test('stripAnswersFence removes ONLY our block from a user message', () => {
  // The user branch must not run the full strip: asking "why did you emit this?" and
  // pasting the fence you are asking about used to arrive with its subject deleted.
  const { stripAnswersFence } = H
  const doc = `Why did you emit this?\n\n${fence('varic-plan', '{"title": "X"}')}\n\n${fence('varic-answers', '{"answers": [{"id": "q1", "option": "a"}]}')}`
  const shown = stripAnswersFence(doc).trim()
  assert.ok(shown.includes('varic-plan'), "the user's own pasted fence was deleted")
  assert.ok(!shown.includes('varic-answers'), 'our composed block was left visible')
})

test('stripAnswersFence is ungated — a malformed answers block is still ours', () => {
  const { stripAnswersFence } = H
  assert.equal(stripAnswersFence(`Hi.\n\n${fence('varic-answers', '{ NOT JSON')}`).trim(), 'Hi.')
})

test('the user\'s own prose around a block is never eaten', () => {
  const doc = `Here is why:\n\n${fence('varic-questions', '{"questions": []}')}\n\nand more.`
  assert.equal(transcriptBody(doc), 'Here is why:\n\nand more.')
})

// ─── the WIRING, not the constant ─────────────────────────────────────────────
//
// Everything above pins `transcriptBody` and `FENCE_ONLY_NOTE` in isolation. That is not
// enough and the gap was demonstrated, not theorised: deleting the
// `|| (content.trim() ? FENCE_ONLY_NOTE : '')` fallback from BOTH ChatTab render sites left
// this suite at 74/74. Outcome 2 silently collapses back into outcome 3 — the vanished-turn
// bug — with a green suite. The constant was pinned; the thing that uses it was not.
//
// So this reads the real transcript source and asserts the marker is wired at every site
// that substitutes for a message body. Source-level, like the build-gate guard tests, and for
// the same reason: the alternative is a full render harness this repo does not have yet.
// (PR #451 review 6)
// The transcript ladder moved from ChatTab.tsx into ChatTab/transcript.tsx when the 1,958-line
// file was split; all three sites below live there now. The file this reads is the one thing
// that has to move with them — a path that no longer exists throws rather than going quietly
// green, which is the one failure mode this block exists to prevent.
// EVALUATED, NOT MATCHED. The first version of these pins was a pair of regexes, and both
// had the text-pin signature the build-gate tests were fixed for: false alarms on safe edits,
// silence on the unsafe one. The attachment regex was satisfied by an unrelated line in a
// different function, so deleting the guard entirely stayed 75/75 green; the marker regex
// went red on a behaviour-preserving extraction and stayed green when the ternary was
// INVERTED — which is the vanished-turn bug itself.
//
// So both are now evaluated the way the build-gate guard is: pull the expression out of the
// real source, bind names, and assert what it DOES. (PR #451 review 7)
const CHAT = readFileSync(join(here, '../src/pages/DevToolsPage/ChatTab/transcript.tsx'), 'utf8')

test('the marker substitution BEHAVES: an emptied body becomes the marker', () => {
  // Located structurally, not by a whole-expression regex: every line that both calls
  // transcriptBody and names the marker, split at the `||`.
  const sites = CHAT.split('\n')
    .map(l => l.trim())
    .filter(l => l.includes('transcriptBody(') && l.includes('FENCE_ONLY_NOTE'))
  assert.ok(sites.length >= 2,
    `expected >= 2 marker substitutions (live trace + reload fallthrough), found ${sites.length}`)

  for (const line of sites) {
    const arg = line.slice(line.indexOf('transcriptBody(') + 15, line.indexOf(')', line.indexOf('transcriptBody(')))
    const after = line.slice(line.indexOf('||') + 2).trim()
    // strip the wrapping parens the ternary sits in, and any trailing `)` from the outer expr
    let fallback = after
    while (fallback.endsWith(')') && (fallback.match(/\(/g) || []).length < (fallback.match(/\)/g) || []).length) {
      fallback = fallback.slice(0, -1)
    }
    fallback = fallback.replace(/^\(/, '').replace(/\)$/, '')

    const root = arg.split('.')[0]
    const evaluate = new Function('transcriptBody', 'FENCE_ONLY_NOTE', root,
      `return transcriptBody(${arg}) || (${fallback})`)
    const MARKER = '<<marker>>'
    const shape = (content) => (arg.includes('.') ? { content } : content)

    assert.equal(evaluate(() => '', MARKER, shape('```varic-plan\n{}\n```')), MARKER,
      `a metadata-only turn does not become the marker — it renders as nothing. Site: ${line}`)
    assert.equal(evaluate(() => '', MARKER, shape('   ')), '',
      `a genuinely empty message was given a marker. Site: ${line}`)
    assert.equal(evaluate(() => 'real text', MARKER, shape('real text')), 'real text',
      `surviving text was replaced by the marker. Site: ${line}`)
  }
})

test('the omission guard BEHAVES: it never drops a non-assistant or attachment-bearing turn', () => {
  // Anchored on `isRetryableError`, which only the omission guard mentions. The first
  // version matched a bare `attachments?.length) return null` and was satisfied by an
  // unrelated line in another function — a pin that could never fail.
  const open = CHAT.indexOf('if (!stripped.trim()')
  assert.notEqual(open, -1, 'the empty-body omission guard was not found at all')
  const close = CHAT.indexOf('return null', open)
  assert.notEqual(close, -1, 'the omission guard no longer returns null')
  const cond = CHAT.slice(open + 4, CHAT.lastIndexOf(')', close)).replace(/\s+/g, ' ').trim()
  const omit = new Function('stripped', 'isRetryableError', 'msg', `return !!(${cond})`)

  assert.equal(omit('', false, { role: 'assistant', attachments: [] }), true,
    `the guard no longer omits an empty assistant turn: ${cond}`)
  assert.equal(omit('', false, { role: 'user', attachments: [{ id: 1 }] }), false,
    `an attachment-only USER message is dropped from the transcript: ${cond}`)
  assert.equal(omit('', false, { role: 'assistant', attachments: [{ id: 1 }] }), false,
    `an attachment-bearing assistant turn is dropped: ${cond}`)
  assert.equal(omit('text', false, { role: 'assistant', attachments: [] }), false,
    `a turn WITH text is dropped: ${cond}`)
  assert.equal(omit('', true, { role: 'error', attachments: [] }), false,
    `a retryable error turn is dropped, so the user cannot retry it: ${cond}`)
})

test('the answers-fence branch keeps a bubble when the turn carries attachments', () => {
  // The third render branch fixed by hand in this file, and the only one still unpinned.
  // The two that gained evaluating pins are the two that stopped regressing, so this one
  // gets the same treatment rather than a comment. (PR #451 review 8)
  const i = CHAT.indexOf('stripAnswersFence(msg.content)')
  assert.notEqual(i, -1, 'the answers-fence branch no longer strips the user message')
  const window = CHAT.slice(i, i + 900)
  const m = window.match(/\{\(([^)]*prose[^)]*)\)\s*\?/)
  assert.ok(m, 'the answers-fence bubble is no longer guarded by an evaluable condition')

  const render = new Function('prose', 'msg', `return !!(${m[1]})`)
  assert.equal(render('some text', { attachments: [] }), true, 'prose alone must render')
  assert.equal(render('', { attachments: [{ id: 1 }] }), true,
    'an attachment-only answers turn renders NOTHING — its attachments are dropped')
  assert.equal(render('', { attachments: [] }), false,
    'an entirely empty answers turn should render no bubble')
})
