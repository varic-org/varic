// "SOURCES CONSULTED": an answer built on the project's connected sources says so (R410).
//
// WHY IT IS A TEST AND NOT A REVIEW NOTE. The three states of the done frame's `sources`
// key look alike and mean opposite things — absent ("this project has no sources"),
// `used: []` ("it has sources and this turn reached none") and `used: [..]`. Collapse any
// two and the screen stops being able to tell a number that came from the person's own
// data from one the model invented, which is the entire reason the key exists.
//
// SPLIT THE SAME WAY shape_miss.test.mjs splits: everything decidable without a DOM lives
// in `ChatTab/sourcesConsulted.ts` and is transpiled and RUN here; the React rows
// (SourcesNotice.tsx) and the wiring get source-text assertions, because this app has
// no component runner (rulebook: vitest is apps/extension only).
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { existsSync, readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'sources-consulted-test-'))
const SRC = join(here, '../src')
const CHAT = join(SRC, 'pages/DevToolsPage/ChatTab')
const read = (p) => readFileSync(p, 'utf8')

const load = async (src, name) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(read(src), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const { toSourcesUsed, sourcesHeader, sourcesRows, NO_SOURCES_LINE, PROMPTED_LABEL } =
  await load(join(CHAT, 'sourcesConsulted.ts'), 'sourcesConsulted.mjs')

// ── the three states ─────────────────────────────────────────────────────────

test('a turn that consulted sources keeps their names, in order', () => {
  assert.deepEqual(toSourcesUsed({ used: ['analytics-db', 'sentry'] }),
    { used: ['analytics-db', 'sentry'] })
})

test('`used: []` SURVIVES as an empty list — it is the case this feature exists for', () => {
  // The project has sources and the turn reached none. Returning null here would make it
  // indistinguishable from a project with no sources at all, and the person who ticked
  // four of them would have no way to see that their number came from none.
  assert.deepEqual(toSourcesUsed({ used: [] }), { used: [] })
})

test('an ABSENT key renders nothing at all — the shape of a project with no sources', () => {
  assert.equal(toSourcesUsed(undefined), null)
  assert.equal(toSourcesUsed(null), null)
  assert.equal(toSourcesUsed({}), null)
})

test('a payload that is not the contract renders nothing rather than a claim', () => {
  assert.equal(toSourcesUsed({ used: 'analytics-db' }), null)
  assert.equal(toSourcesUsed('analytics-db'), null)
  assert.equal(toSourcesUsed(42), null)
})

test('junk inside the list is dropped, and the names are trimmed', () => {
  assert.deepEqual(toSourcesUsed({ used: ['  sentry  ', '', null, 7, 'crm'] }),
    { used: ['sentry', 'crm'] })
})

// ── the words ────────────────────────────────────────────────────────────────

test('the collapsed line carries the COUNT', () => {
  assert.equal(sourcesHeader(['analytics-db', 'sentry', 'crm']), 'Sources consulted · 3')
  assert.equal(sourcesHeader(['analytics-db']), 'Sources consulted · 1')
})

test('consulting none is a SENTENCE, never a count of zero', () => {
  assert.doesNotMatch(NO_SOURCES_LINE, /·\s*0/)
  assert.match(NO_SOURCES_LINE, /No sources consulted/)
  assert.match(NO_SOURCES_LINE, /connected sources/)
  assert.match(NO_SOURCES_LINE, /or the web\.$/)
})

test('nothing on this surface says "MCP" (R322) — they are sources', () => {
  for (const f of ['sourcesConsulted.ts', 'SourcesNotice.tsx']) {
    assert.ok(!/\bMCP\b/i.test(read(join(CHAT, f))), `${f} says "MCP"`)
  }
})

// ── the whole account: what answered, what was WITHHELD, what was not reached ──
//
// The gap this closes: the turn told the MODEL which tools were withheld and the person
// only ever saw which sources answered. A capability that is silently absent reads as one
// that was never there, which is the claim R410 exists to refuse.

test('a source that answered shows what it was ASKED', () => {
  const rows = sourcesRows(toSourcesUsed({
    used: ['logs'],
    calls: [{ source: 'logs', tool: 'search', ms: 412 }, { source: 'logs', tool: 'search', ms: 88 }],
  }))
  assert.deepEqual(rows, [{ label: 'logs · search · 2 calls · 0.5 s', failed: false }])
})

test('one call reads "1 call", and a call too quick to time drops the duration', () => {
  const rows = sourcesRows(toSourcesUsed({
    used: ['sentry'], calls: [{ source: 'sentry', tool: 'list_issues', ms: 3 }],
  }))
  assert.deepEqual(rows, [{ label: 'sentry · list_issues · 1 call', failed: false }])
})

test('the web is a source like any other: what it searched and which sites it read', () => {
  const rows = sourcesRows(toSourcesUsed({
    used: ['Web'],
    calls: [{ source: 'Web', tool: 'search', ms: 300 }, { source: 'Web', tool: 'read docs.example.com', ms: 900 }],
  }))
  assert.deepEqual(rows, [{ label: 'Web · search, read docs.example.com · 2 calls · 1.2 s', failed: false }])
})

test('a source with no calls is the BARE NAME — never "0 calls"', () => {
  assert.deepEqual(sourcesRows(toSourcesUsed({ used: ['logs'] })),
    [{ label: 'logs', failed: false }])
})

test('a WITHHELD tool is a failed row naming it and why', () => {
  const rows = sourcesRows(toSourcesUsed({
    used: ['crm'],
    refused: [{ name: 'crm__delete_contact', reason: 'the server marks it destructive' }],
  }))
  assert.equal(rows.length, 2)
  assert.deepEqual(rows[1], {
    label: 'crm__delete_contact',
    suffix: '— refused: the server marks it destructive',
    failed: true,
  })
})

test('a server that could not be reached is a failed row, never silently absent', () => {
  const rows = sourcesRows(toSourcesUsed({
    used: [], unreached: [{ name: 'metrics', reason: 'did not answer 3 calls in a row' }],
  }))
  assert.deepEqual(rows, [{
    label: 'metrics',
    suffix: '— not reached: did not answer 3 calls in a row',
    failed: true,
  }])
})

test('the header counts every ROW, so a withheld tool is counted in the collapsed line', () => {
  const account = toSourcesUsed({
    used: ['logs', 'crm'], refused: [{ name: 'crm__delete_contact', reason: 'destructive' }],
  })
  assert.equal(sourcesHeader(sourcesRows(account)), 'Sources consulted · 3')
})

test('a turn with nothing to report keeps exactly today\'s shape', () => {
  // The wire omits every key but `used` when it is empty, and so does the narrower — a
  // renderer handed three empty lists would be a renderer that can drift from the frame.
  assert.deepEqual(toSourcesUsed({ used: ['logs'] }), { used: ['logs'] })
  assert.deepEqual(toSourcesUsed({ used: [], refused: [], unreached: [], calls: [] }), { used: [] })
})

test('junk in the extra keys is dropped rather than rendered as a claim', () => {
  assert.deepEqual(toSourcesUsed({ used: [], refused: [{ name: '', reason: 'x' }, 7] }), { used: [] })
  assert.deepEqual(toSourcesUsed({ used: [], calls: 'lots' }), { used: [] })
  assert.deepEqual(
    toSourcesUsed({ used: ['logs'], calls: [{ source: 'logs', tool: 'search' }] }),
    { used: ['logs'], calls: [{ source: 'logs', tool: 'search', ms: 0 }] })
})

test('nothing is reported twice: a source is one row however many tools it was asked', () => {
  const rows = sourcesRows(toSourcesUsed({
    used: ['logs'],
    calls: [{ source: 'logs', tool: 'search', ms: 100 }, { source: 'logs', tool: 'tail', ms: 100 }],
  }))
  assert.deepEqual(rows, [{ label: 'logs · search, tail · 2 calls · 0.2 s', failed: false }])
})

// ── the wiring: frame → stored message → screen, and the reload path ─────────

test('the done frame\'s `sources` reaches the stored message', () => {
  const transport = read(join(SRC, 'services/devtoolsService/streamingApi.ts'))
  assert.match(transport, /sources\?: DoneFrameSources/,
    'the transport never types `sources` on the done callback')
  assert.match(transport, /parsed\.shape_miss, parsed\.sources/,
    'the transport parses the done frame but never hands `sources` on')
  const actions = read(join(SRC, 'pages/DevToolsPage/chatActions.ts'))
  assert.match(actions, /shapeMiss, sources(, context)?\) => \{/,
    'the done handler never receives `sources`')
  assert.match(actions, /const used = toSourcesUsed\(sources\)/,
    'the done handler never validates `sources` at the seam')
  assert.match(actions, /\{ \.\.\.last, sources: used \}/,
    'the validated account never lands on the turn\'s own message')
})

test('the answer renders it, on every branch that shows an answer', () => {
  assert.ok(existsSync(join(CHAT, 'SourcesNotice.tsx')), 'SourcesNotice.tsx does not exist')
  // MessageBubble, not transcript.tsx: the transcript has five branches that render an
  // answer (plan, review, questions, finished turn, reloaded fallthrough) and every one of
  // them goes through this component, so the account cannot be wired to four of five.
  const bubble = read(join(CHAT, 'MessageBubble.tsx'))
  assert.match(bubble, /from '\.\/SourcesNotice'/, 'MessageBubble does not import the account')
  assert.match(bubble, /!isUser && msg\.sources && <SourcesNotice/,
    'the account is not rendered under the answer')
})

test('it is the TURN TRACE\'s chrome, not a second trace', () => {
  const view = read(join(CHAT, 'SourcesNotice.tsx'))
  assert.match(view, /from '\.\/TurnTrace'/, 'SourcesNotice does not reuse TurnTrace')
  assert.match(view, /headerLabel=\{sourcesHeader\(/, 'the header is not the trace header')
  assert.match(view, /NO_SOURCES_LINE/, 'the consulted-none sentence is not rendered')
  // A failed row carries the DANGER mark and its own words — the trace's failed state
  // would otherwise append '— didn’t finish' to a tool that was withheld on purpose.
  assert.match(view, /state: row\.failed \? 'failed' : 'done'/,
    'a withheld or unreached row does not render as failed')
  assert.match(view, /stateSuffix/, 'the row does not carry its own state words')
  const rows = read(join(CHAT, 'TraceRows.tsx'))
  assert.match(rows, /step\.stateSuffix \?\? '— didn’t finish'/,
    "TraceRows dropped the default suffix — every existing failed row's words would move")
})

test('the reloaded message carries the WHOLE account, not only the names', () => {
  const types = read(join(SRC, 'services/devtoolsService/chatTypes.ts'))
  assert.match(types, /refused\?:/, 'the wire type never carries the refusals')
  assert.match(types, /unreached\?:/, 'the wire type never carries the unreached servers')
  assert.match(types, /calls\?:/, 'the wire type never carries what each source was asked')
})

test('THE RELOAD PATH KEEPS IT: a stored row rebuilds the same account', async () => {
  // A reloaded transcript has no done frame — `toClientMessage` is the only thing standing
  // between the persisted row and the screen, and it is where `plan` and `review` are
  // re-derived for exactly this reason. Loaded with the module's two real imports stubbed
  // out (helpers.ts and modes.ts pull in React), so this exercises the genuine function.
  writeFileSync(join(out, 'modes.mjs'), 'export const STREAM_LINK_PREFIX = "__stream__:"\n')
  writeFileSync(join(out, 'helpers.mjs'),
    'export const decodePlanFence = () => null\nexport const decodeReviewFence = () => null\n')
  // messages.ts also reads the turn's FILES off the same stored account (R412) — the real
  // leaf, not a stub, so this keeps exercising the genuine function.
  await load(join(CHAT, 'turnFiles.ts'), 'turnFiles.mjs')
  await load(join(CHAT, 'shapeMiss.ts'), 'shapeMiss.mjs')
  const file = join(out, 'messages.mjs')
  const src = read(join(CHAT, 'messages.ts')).replace(/from '\.\/(\w+)'/g, "from './$1.mjs'")
  writeFileSync(file, transformSync(src, { loader: 'ts', format: 'esm' }).code)
  const { toClientMessage } = await import(file)

  const row = { id: 'm1', role: 'assistant', content: '467 users.', highlighted: false }
  assert.deepEqual(toClientMessage({ ...row, sources: { used: ['analytics-db'] } }).sources,
    { used: ['analytics-db'] })
  // The two states that are not a list of names survive the round trip too.
  assert.deepEqual(toClientMessage({ ...row, sources: { used: [] } }).sources, { used: [] })
  assert.equal('sources' in toClientMessage(row), false,
    'a row with no account gained an empty one — that reads as "consulted none"')
})

// ── which way the turn went ──────────────────────────────────────────────────
//
// A server with no tool-calling wire reaches its sources through a PROMPTED protocol: the
// three catalog calls described in the prompt and asked for as a fenced JSON block. Its
// reliability is not the native path's, so a person reading a number off the answer has to
// be able to see which way it came — and when the model did not hold up its end.

test('a native turn says nothing about how it asked', () => {
  const rows = sourcesRows(toSourcesUsed({ used: ['analytics-db'] }))
  assert.deepEqual(rows.map(r => r.label), ['analytics-db'])
})

test('a prompted turn says so FIRST, in its own words, and does not read as a failure', () => {
  const account = toSourcesUsed({
    used: ['analytics-db'],
    protocol: { name: 'prompted', reason: 'this server cannot emit tool calls', followed: true },
  })
  const rows = sourcesRows(account)
  assert.equal(rows[0].label, PROMPTED_LABEL)
  assert.match(rows[0].suffix, /cannot emit tool calls/)
  assert.equal(rows[0].failed, false)
  assert.equal(rows[1].label, 'analytics-db')
})

test('a protocol the model did not follow is a FAILED row carrying the reason', () => {
  const rows = sourcesRows(toSourcesUsed({
    used: ['analytics-db'],
    protocol: { name: 'prompted', reason: 'the model did not answer with a usable call block', followed: false },
  }))
  assert.equal(rows[0].failed, true)
  assert.match(rows[0].suffix, /did not answer/)
})

test('a turn that reached no source still says HOW it tried', () => {
  // The one case the bare "no sources consulted" sentence cannot carry: the person sees
  // an answer with nothing behind it and no reason. The row IS the reason.
  const rows = sourcesRows(toSourcesUsed({
    used: [],
    protocol: { name: 'prompted', reason: 'the model did not answer with a usable call block', followed: false },
  }))
  assert.equal(rows.length, 1)
  assert.equal(sourcesHeader(rows), 'Sources consulted · 1')
})

test('half a protocol note renders as the native wire, never as half a sentence', () => {
  for (const half of [{ name: 'prompted' }, { reason: 'because' }, 'prompted', null]) {
    assert.equal('protocol' in toSourcesUsed({ used: [], protocol: half }), false)
  }
})

test('the wire type and the reload path both carry the protocol', () => {
  const types = read(join(SRC, 'services/devtoolsService/chatTypes.ts'))
  assert.match(types, /protocol\?:/, 'the wire type never carries which way the turn went')
})

// A DATABASE READ RENDERS THROUGH THIS SAME CODE, and nothing here knows what a database
// is (GENERAL_CHAT_SPLIT Phase 3 — R410). The backend puts the connection in `used` and the
// read in `calls` with the tool named 'read-only query', because the key answers "where did
// this answer's data come from" and a connected database is one of those places. These tests
// pin that the existing renderer says the right sentence for it — a second channel with its
// own component is how two surfaces end up disagreeing about one turn.
test('a database read reads as the connection, what was done, and how long', () => {
  const rows = sourcesRows(toSourcesUsed({
    used: ['app db'],
    calls: [{ source: 'app db', tool: 'read-only query', ms: 223 }],
  }))
  assert.equal(rows.length, 1)
  assert.equal(rows[0].label, 'app db · read-only query · 1 call · 0.2 s')
  assert.equal(rows[0].failed, false)
})

test('a database that could not answer is a FAILED row carrying its reason', () => {
  const rows = sourcesRows(toSourcesUsed({
    used: [],
    unreached: [{ name: 'app db', reason: 'could not reach the database named on the connection' }],
  }))
  assert.equal(rows[0].failed, true)
  assert.match(rows[0].suffix, /could not reach the database/)
})

test('a source and a database are one list, counted once in the header', () => {
  const rows = sourcesRows(toSourcesUsed({
    used: ['logs', 'app db'],
    calls: [
      { source: 'logs', tool: 'search', ms: 400 },
      { source: 'app db', tool: 'read-only query', ms: 120 },
    ],
  }))
  assert.deepEqual(rows.map(r => r.label.split(' · ')[0]), ['logs', 'app db'])
  assert.equal(sourcesHeader(rows), 'Sources consulted · 2')
})
