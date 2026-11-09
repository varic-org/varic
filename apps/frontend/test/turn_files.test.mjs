// A FILE A TURN WROTE IS DOWNLOADABLE FROM THE TRANSCRIPT (R412).
//
// `write_output` stores the bytes on both planes and the reference rides the assistant
// message's `sources.files`. Until this row existed the model could say "I've written the
// CSV" and the person had nothing to click — the exact failure the account half of R410
// was built to refuse, reproduced one layer up.
//
// TWO STATES, TWO DIFFERENT THINGS TO RENDER, and collapsing them is what this pins:
//   `{id, kind, media_type, name, size, url}` — stored: a download link, its name, its size.
//   `{name, error}`                           — the store REFUSED it: the reason, and NO
//                                               href. A dead link is worse than no link,
//                                               because the model already promised the file.
//
// SPLIT THE SAME WAY sources_consulted.test.mjs splits: the narrowing and the words live in
// the leaf `ChatTab/turnFiles.ts` and are transpiled and RUN here; the React row
// (DownloadRow.tsx) and the two wiring paths get source-text assertions, because this app has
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
const out = mkdtempSync(join(tmpdir(), 'turn-files-test-'))
const SRC = join(here, '../src')
const CHAT = join(SRC, 'pages/DevToolsPage/ChatTab')
const read = (p) => readFileSync(p, 'utf8')

const load = async (src, name) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(read(src), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const { toTurnFiles, isStored, sizeText, downloadLabel, failedText, nameParts } =
  await load(join(CHAT, 'turnFiles.ts'), 'turnFiles.mjs')

const STORED = {
  id: 'a1',
  kind: 'file',
  media_type: 'text/csv',
  name: 'intercept-users-30d.csv',
  size: 2048,
  url: '/api/devtools/attachments/a1/?project_id=7',
}

// ── the two states ───────────────────────────────────────────────────────────

test('a stored file keeps everything the download row needs', () => {
  assert.deepEqual(toTurnFiles([STORED]), [STORED])
  assert.equal(isStored(toTurnFiles([STORED])[0]), true)
})

test('a file the store REFUSED keeps its reason and gains no url', () => {
  const [f] = toTurnFiles([{ name: 'rows.csv', error: 'No space left on device' }])
  assert.deepEqual(f, { name: 'rows.csv', error: 'No space left on device' })
  assert.equal(isStored(f), false)
  assert.equal('url' in f, false, 'a refused file gained a url — that is a dead link')
})

test('the failure is a SENTENCE about the file, not a status code', () => {
  const text = failedText({ name: 'rows.csv', error: 'No space left on device' })
  assert.match(text, /No space left on device/)
  assert.match(text, /saved/)
  assert.doesNotMatch(text, /undefined|\[object|\n/)
})

test('an absent or malformed key renders nothing rather than an empty row', () => {
  for (const raw of [undefined, null, 'rows.csv', 42, {}]) {
    assert.deepEqual(toTurnFiles(raw), [])
  }
})

test('an entry with neither a url nor a reason is DROPPED — it can say nothing true', () => {
  assert.deepEqual(toTurnFiles([{ name: 'rows.csv' }, { size: 10 }, null, 'x']), [])
})

test('both states survive in one list, in the order the turn wrote them', () => {
  const files = toTurnFiles([STORED, { name: 'big.json', error: 'No space left on device' }])
  assert.equal(files.length, 2)
  assert.equal(files[0].name, 'intercept-users-30d.csv')
  assert.equal(files[1].error, 'No space left on device')
})

// ── the words on the chip ────────────────────────────────────────────────────

test('the size reads the way a person writes it', () => {
  assert.equal(sizeText(900), '900 B')
  assert.equal(sizeText(2048), '2 KB')
  assert.equal(sizeText(5 * 1024 * 1024), '5 MB')
})

test('the chip names the format it will hand over', () => {
  assert.equal(downloadLabel('intercept-users-30d.csv'), 'Download as CSV')
  assert.equal(downloadLabel('notes.md'), 'Download as MD')
  // No extension = no claim about the format. "Download as" with nothing after it is
  // worse than the plain verb.
  assert.equal(downloadLabel('rows'), 'Download')
})

// ── the row itself ───────────────────────────────────────────────────────────

test('the row is a real download link wearing the attachment chip', () => {
  assert.ok(existsSync(join(CHAT, 'DownloadRow.tsx')), 'DownloadRow.tsx does not exist')
  const view = read(join(CHAT, 'DownloadRow.tsx'))
  assert.match(view, /<Link\b/, 'the stored file is not a link')
  assert.match(view, /href=\{f\.url\}/, 'the link does not point at the stored file')
  assert.match(view, /download=/, 'the link does not ask the browser to download')
  assert.match(view, /\{downloadLabel\(/, 'the chip never names the format')
  assert.match(view, /sizeText\(f\.size\)/, 'the row never shows the size')
  // The mockup's download row IS the attachment chip: bg.subtle, radius 8, px8 py6,
  // FileText at 14. Same look as a file the PERSON attached, one row up the transcript.
  assert.match(view, /<FileText size=\{14\}/)
  assert.match(view, /borderRadius="8px"/)
  assert.match(view, /px="8px"/)
  assert.match(view, /py="6px"/)
  assert.match(view, /colors\.sectionBg/)
})

test('a refused file renders its reason and NO link', () => {
  const view = read(join(CHAT, 'DownloadRow.tsx'))
  // From where the reason is RENDERED (the last mention, not the import) to the end of
  // the file: the refused branch is the ternary's else, so nothing below it may link.
  const failed = view.slice(view.lastIndexOf('failedText'))
  assert.ok(view.includes('failedText('), 'the refused branch never renders its reason')
  assert.doesNotMatch(failed, /href=/, 'the refused branch renders an href — a dead link')
})

// ── the two paths that reach it ──────────────────────────────────────────────

test('the LIVE turn: the done frame\'s files land on the turn\'s own message', () => {
  const types = read(join(SRC, 'services/devtoolsService/chatTypes.ts'))
  assert.match(types, /files\?:/, 'the wire type never carries the turn\'s files')
  const actions = read(join(SRC, 'pages/DevToolsPage/chatActions.ts'))
  assert.match(actions, /toTurnFiles\(sources\?\.files\)/,
    'the done handler never reads the frame\'s files through the narrower')
  assert.match(actions, /\{ \.\.\.last, files \}/,
    'the validated files never land on the turn\'s own message')
})

test('THE RELOAD PATH KEEPS THE ROW: a stored message rebuilds the same files', async () => {
  // A reloaded transcript has no done frame. `toClientMessage` is the only thing between
  // the persisted row and the screen — the same seam `plan`, `review` and `sources` are
  // re-derived at, and the same stubs sources_consulted.test.mjs uses, so this runs the
  // genuine function rather than asserting on its text.
  writeFileSync(join(out, 'modes.mjs'), 'export const STREAM_LINK_PREFIX = "__stream__:"\n')
  writeFileSync(join(out, 'helpers.mjs'),
    'export const decodePlanFence = () => null\nexport const decodeReviewFence = () => null\n')
  // Its two other real leaves, transpiled beside it — `toTurnFiles` and `toSourcesUsed`
  // are the genuine narrowers, so this exercises the whole reload seam.
  await load(join(CHAT, 'sourcesConsulted.ts'), 'sourcesConsulted.mjs')
  await load(join(CHAT, 'shapeMiss.ts'), 'shapeMiss.mjs')
  const file = join(out, 'messages.mjs')
  const src = read(join(CHAT, 'messages.ts')).replace(/from '\.\/(\w+)'/g, "from './$1.mjs'")
  writeFileSync(file, transformSync(src, { loader: 'ts', format: 'esm' }).code)
  const { toClientMessage } = await import(file)

  const row = { id: 'm1', role: 'assistant', content: 'Here it is.', highlighted: false }
  // The files ride `sources` on the row, which is where BOTH planes persist them
  // (`store_turn_outputs` rewrites the account with a `files` key) — so the refused
  // entry, which has no attachment row at all, survives a reload too.
  assert.deepEqual(
    toClientMessage({ ...row, sources: { used: ['analytics-db'], files: [STORED] } }).files,
    [STORED])
  assert.deepEqual(
    toClientMessage({ ...row, sources: { files: [{ name: 'rows.csv', error: 'disk full' }] } }).files,
    [{ name: 'rows.csv', error: 'disk full' }])
  // A turn that wrote nothing gains no key — an empty row under an answer is chrome.
  assert.equal('files' in toClientMessage({ ...row, sources: { used: [] } }), false)
  assert.equal('files' in toClientMessage(row), false)
  // …and a project with NO connected source that wrote a file still gets its row: the
  // account then has no `used` key at all, so nothing may gate the files on it.
  assert.equal('sources' in toClientMessage({ ...row, sources: { files: [STORED] } }), false)
})

test('the answer renders it, under the answer and above the cost line', () => {
  const bubble = read(join(CHAT, 'MessageBubble.tsx'))
  assert.match(bubble, /from '\.\/DownloadRow'/, 'MessageBubble does not import the download row')
  assert.match(bubble, /!isUser && msg\.files && <DownloadRow/,
    'the download row is not rendered under the answer')
  // Order is the mockup's: the answer, then what it wrote, then what it consulted, then
  // the cost line. A download that sits below the cost line is below the fold of a turn.
  const answer = bubble.indexOf('<AnswerMarkdown>')
  const files = bubble.indexOf('<DownloadRow')
  const sources = bubble.indexOf('<SourcesNotice')
  const cost = bubble.indexOf('formatCost(msg.cost_usd)')
  assert.ok(answer < files && files < sources && sources < cost,
    `the download row is in the wrong place (answer ${answer}, files ${files}, sources ${sources}, cost ${cost})`)
})

test('a long file name gives way in the middle: the chip keeps its kind and size readable', () => {
  assert.deepEqual(nameParts('pdf-fix2-20261025-0457.pdf'), { stem: 'pdf-fix2-20261025-0457', ext: '.pdf' })
  assert.deepEqual(nameParts('report.final.csv'), { stem: 'report.final', ext: '.csv' })
  assert.deepEqual(nameParts('rows'), { stem: 'rows', ext: '' })
  assert.deepEqual(nameParts('.env'), { stem: '.env', ext: '' })
  const view = readFileSync(join(here, '../src/pages/DevToolsPage/ChatTab/DownloadRow.tsx'), 'utf8')
  assert.match(view, /downloadLabel\(f\.name\)\}\s*<\/Span>/, 'the label is drawn')
  assert.match(view, /whiteSpace="nowrap" flexShrink=\{0\}>\s*\{downloadLabel/, 'the label never shrinks')
  assert.match(view, /flexShrink=\{0\}[^>]*>\s*\{`\$\{nameParts\(f\.name\)\.ext\} · \$\{sizeText/, 'extension and size never shrink')
})
