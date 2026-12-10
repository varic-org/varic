// The composer's SOURCES PICKER: a checkbox per connection, all on by default, and the
// selection rides the send as `sources` (Ashwani 2026-09-23; GENERAL_CHAT_SPLIT_PLAN Phase 2).
//
// SOURCE-TEXT assertions, said plainly: the picker is a React popover and this app has no
// component runner (rulebook: vitest is apps/extension only). What is cheap to pin and
// invisible when wrong: the picker exists, the toolbar (composerCard.tsx holds the toolbar
// strip — mic, attach, model — so that is where it mounts) imports it, the word "MCP" never
// appears in it (R322; mcp_word.test.mjs bans it repo-wide, this names the new file), and the
// selection actually reaches the wire — sendPipeline hands `sources` to startChatStream and
// the streaming transport writes it into the POST body. A picker whose choice never leaves
// the component is the failure this exists to catch.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const CHAT = join(here, '../src/pages/DevToolsPage/ChatTab')
const PICKER = join(CHAT, 'SourcesPicker.tsx')
const read = (p) => readFileSync(p, 'utf8')

test('the picker exists, the composer toolbar mounts it, and it never says "MCP"', () => {
  assert.ok(existsSync(PICKER), 'ChatTab/SourcesPicker.tsx does not exist')
  const picker = read(PICKER)
  assert.ok(!/\bMCP\b/.test(picker), 'the picker says "MCP" — R322 keeps the word off this surface')
  assert.match(read(join(CHAT, 'composerCard.tsx')), /from '\.\/SourcesPicker'/,
    'composerCard.tsx does not import the picker — there is no door to it')
})

test('the selection reaches the wire as `sources`', () => {
  const pipeline = read(join(CHAT, 'sendPipeline.ts'))
  assert.match(pipeline, /startChatStream\([\s\S]*?\bsources\b[\s\S]*?\)/,
    'sendPipeline never hands `sources` to startChatStream')
  const transport = read(join(here, '../src/services/devtoolsService/streamingApi.ts'))
  assert.match(transport, /body: JSON\.stringify\(\{[^}]*\bsources\b/,
    'the chat POST body carries no `sources` field')
})

// ── the popover's two states (Ashwani 2026-09-24, in front of the running app: "make
//    popover little big.. more visual not looking good") ──────────────────────────────
//
// Approved spec. Same SOURCE-TEXT discipline as above — what is asserted is the handful of
// facts that are invisible when wrong and that a later tidy-up would quietly undo.

const UI = join(here, '../../../packages/ui/src/components')

test('the empty state is an offer, not a shrug: chip, headline, body, example, door', () => {
  const src = read(PICKER)
  const copy = Object.fromEntries(
    [...src.matchAll(/^const (EMPTY_[A-Z_]+) =\s*\n?\s*(['"])([\s\S]*?)\2/gm)].map(m => [m[1], m[3]]),
  )
  assert.ok(copy.EMPTY_HEADLINE, 'no EMPTY_HEADLINE const — the empty state has no headline')
  assert.ok(copy.EMPTY_BODY, 'no EMPTY_BODY const')
  // TWO examples since 2026-09-24 — one about the code, one analytic — because the pair is
  // what shows the RANGE. Their words are pinned in chat_ask_hints.test.mjs.
  assert.ok(copy.EMPTY_EXAMPLE_CODE && copy.EMPTY_EXAMPLE_DATA,
    'the empty state no longer names both example questions — they are the whole reason it '
    + 'persuades: two questions the person actually has, one answered from the code and one '
    + 'from a connected source')
  for (const [name, line] of Object.entries(copy)) {
    assert.doesNotMatch(line, /\bMCP\b/i, `${name} names the protocol (R322)`)
  }
  assert.match(copy.EMPTY_BODY, /connect/i, 'the body never says what is missing')
  // The chip and the example block are the "more visual" half of the ask; a restyle that
  // drops either leaves the shrug it replaced.
  assert.match(src, /bg="accent\.subtle"[\s\S]{0,120}PlugIcon/,
    'the empty state has no accent icon chip holding the plug')
  assert.match(src, /bg="bg\.subtle"[\s\S]{0,200}EMPTY_EXAMPLE/,
    'the example is not set in its own bg.subtle block')
})

// A workspace's AI Chat has no project: its empty state must not speak of one. And GitHub is
// promised only with where to connect it — the Integrations page on a Varic server, the
// person's own under Settings › This computer in the desktop app.
test('the empty state fits the chat it is in: workspace or project, server or this computer', () => {
  const src = read(PICKER)
  const body = name => new RegExp(`^const ${name} =([\\s\\S]*?)\\n(?=//|const|\\n)`, 'm').exec(src)?.[1] ?? ''
  const project = body('EMPTY_BODY'), workspace = body('EMPTY_BODY_WORKSPACE')
  assert.match(project, /this project's services on the Integrations page/)
  assert.match(workspace, /this workspace's services on the Integrations page/)
  assert.doesNotMatch(workspace, /project|the code/i, 'a chat with no project is told about a project')
  assert.doesNotMatch(project + workspace, /GitHub/, 'GitHub is named without saying where it is connected')
  assert.match(body('EMPTY_GITHUB'), /Connect GitHub there too[\s\S]*repositories/)
  assert.match(body('EMPTY_GITHUB_HERE'), /your own GitHub under Settings › This computer/)
  assert.match(src, /workspace \? EMPTY_BODY_WORKSPACE : EMPTY_BODY/, 'the picker never picks between them')
  assert.match(src, /isAppBackendHost\(\) \? EMPTY_GITHUB_HERE : EMPTY_GITHUB/)
  assert.match(read(join(CHAT, 'composerCard.tsx')), /workspace=\{onWorkspace\}/,
    'the composer never tells the picker it is a workspace chat')
})

test('the Done button is gone — ticks apply live, so a confirm button was decoration', () => {
  const src = read(PICKER)
  assert.doesNotMatch(src, />\s*Done\s*</, 'the popover still offers a Done button')
  assert.equal((src.match(/onClick/g) ?? []).length, 3,
    'the popover has grown a click target — it has exactly three: the Integrations door, '
    + 'the select-all toggle, and Try again when the team server did not answer')
})

test('a row stacks name over host, so it reads at a glance and the row has height', () => {
  const src = read(PICKER)
  assert.doesNotMatch(src, /align="baseline"/,
    'the row is still the baseline-aligned Flex — name and host must stack')
  const row = /label=\{([\s\S]*?)\n\s*\}\n/.exec(src)
  assert.ok(row, 'no Checkbox label block to read')
  const name = row[1].indexOf('s.name')
  const host = row[1].indexOf('s.host')
  assert.ok(name !== -1 && host !== -1, 'a row no longer renders both the name and the host')
  assert.ok(name < host, 'the host is rendered above the name')
  assert.match(row[1], /textOverflow="ellipsis"/, 'a long host is not truncated')
})

test('the list scrolls, and the header and footer stay put outside it', () => {
  const src = read(PICKER)
  const scroller = src.indexOf('maxH="280px"')
  assert.notEqual(scroller, -1, 'the list has no max height, so a long list grows the popover')
  assert.match(src.slice(scroller, scroller + 200), /overflowY="auto"/,
    'the capped list does not scroll — rows past the cap are unreachable')
  const close = src.indexOf('</Box>', src.indexOf('sources.map', scroller))
  assert.ok(src.indexOf("Answer using'") !== -1 || src.indexOf('>Answer using<') !== -1)
  assert.ok(src.indexOf('>Answer using<') < scroller,
    'the header scrolled away with the list')
  assert.ok(src.indexOf('{defaultsLine(sources)}') > close,
    'the footer is inside the scroller — it must stay visible')
})

test('the select-all toggle says what it will do, both ways round', () => {
  const src = read(PICKER)
  assert.match(src, /Turn all off/, 'no bulk toggle')
  assert.match(src, /Turn all on/, 'the bulk toggle never offers the way back')
  assert.match(src, /selected\.length === 0/,
    'the toggle label is not keyed on whether anything is on')
})

test('the picker renders nothing while the project\'s connections are still loading', () => {
  const src = read(PICKER)
  assert.match(src, /if \(!sources\) return null/,
    'a loading project flashes the "nothing connected" offer at someone who has connected things')
  assert.match(read(join(CHAT, 'sourcesState.ts')), /Connection\[\] \| null/,
    'sourcesState cannot say "still loading" — it starts at [], which reads as "nothing connected"')
})

test('the Checkbox primitive owns its focus ring, so no caller repeats it', () => {
  const src = read(join(UI, 'Checkbox.tsx'))
  assert.match(src, /focus-visible/,
    'packages/ui Checkbox has no focus-visible styling — a keyboard user cannot see where they are')
  assert.match(src, /boxShadow: 'focus'/, 'the ring is not the theme focus shadow')
  assert.doesNotMatch(read(PICKER), /focus-visible/,
    'the picker re-states the focus ring the primitive now owns')
})

test('ChatSource calls the host a host — the field held a host and was named `kind`', () => {
  const leaf = read(join(CHAT, 'chatSources.ts'))
  assert.match(leaf, /^\s*host: string/m, 'ChatSource has no `host`')
  assert.doesNotMatch(leaf, /\bkind:/, 'the old `kind` field survives in the leaf')
  assert.doesNotMatch(read(PICKER), /\.kind\b/, 'the picker still reads `.kind`')
})
