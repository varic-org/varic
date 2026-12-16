// GENERAL CHAT IS A PLAIN CHAT. A STREAM IS WHERE BUILDING HAPPENS.
//
// Ashwani, 2026-09-24, in front of the running app: opening a project lands in General and
// it was still dressed as a build surface — "What should the agents do?", a Plan chip, Ask
// the consul and Extract tickets in the "+" menu. None of those belong to a chat whose only
// job is answering questions about this codebase. They stay in a STREAM, untouched.
//
// The fourth change is the opposite move: the Sources button used to render NOTHING when the
// project had no dialable connection (an earlier instruction, since retracted), so the one
// place that could say "connect something" was invisible exactly when it mattered. It always
// renders now, and with nothing connected its popover offers the door to Integrations.
//
// ONE PREDICATE, `modes.isGeneralChat`. Every surface that has to know asks it — the roster,
// the send, the composer, the shell — rather than each spelling `streamId == null` again.
// The first test EXECUTES the real roster; the rest are SOURCE-TEXT assertions, because this
// app has no component runner (rulebook: vitest is apps/extension only) and these are
// exactly the wirings that go wrong silently.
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
const PAGE = join(here, '../src/pages/DevToolsPage')
const CHAT = join(PAGE, 'ChatTab')
const read = (p) => readFileSync(p, 'utf8')
const chat = (f) => read(join(CHAT, f))

// modes.ts is a leaf but for its lucide icons, which are values in the roster rows. Swapped
// for markers so the module can run outside a bundler — the roster's SHAPE is what is under
// test, and nothing here looks at the glyph.
const out = mkdtempSync(join(tmpdir(), 'general-chat-plain-'))
const modesFile = join(out, 'modes.mjs')
writeFileSync(modesFile, transformSync(
  chat('modes.ts').replace(/^import .*@varic\/ui\/icons'.*$/m, 'const Brain = "Brain", ListChecks = "ListChecks";'),
  { loader: 'ts', format: 'esm' },
).code)
const { chatModes, isGeneralChat } = await import(modesFile)

// ── 1. the roster ────────────────────────────────────────────────────────────────

test('General arms nothing at all — an EMPTY roster, not a disabled one', () => {
  for (const isLocal of [true, false]) {
    const chips = chatModes({ isLocal, isGeneral: true, modelName: 'Sonnet 4.6', modelRuntime: 'claude' })
    assert.deepEqual(chips, [],
      `General still offers ${chips.map(c => c.label).join(', ')} — a plain chat arms no mode, `
      + 'and an empty roster is what makes both surfaces render no row at all')
  }
})

test('a stream still offers Plan and Review, wherever the project runs', () => {
  const chips = chatModes({ isGeneral: false, modelName: 'Sonnet 4.6', modelRuntime: 'claude' })
  assert.deepEqual(chips.map(c => c.label), ['Plan', 'Review'])
  assert.ok(chips.every(c => c.armable), 'a stream arms both')
})

test('the predicate is one function, and it is what "General" means everywhere', () => {
  assert.equal(isGeneralChat(null), true)
  assert.equal(isGeneralChat(undefined), true, 'the prop is optional — an absent stream is General')
  assert.equal(isGeneralChat(7), false)
  assert.equal(isGeneralChat(0), false, 'stream 0 is a stream')
})

test('every surface that scopes itself asks that predicate rather than re-deriving it', () => {
  for (const [file, src] of [
    ['modelState.ts', chat('modelState.ts')],   // the roster + what it hands the views
    ['sendPipeline.ts', chat('sendPipeline.ts')], // the send
  ]) {
    assert.match(src, /\bisGeneralChat\b/,
      `${file} does not use modes.isGeneralChat — a second spelling of "General" is how the `
      + 'composer and the send came to disagree about which chat this is')
  }
})

test('a send from General carries no mode, whatever a stored turn was stamped with', () => {
  // A General transcript can hold a mode-stamped turn from before this split, and the
  // answers-send re-arms the mode its ASKING turn ran under (`modeOverride`). In General
  // that would re-arm a mode this chat no longer has.
  const src = chat('sendPipeline.ts')
  const line = /const sentMode = ([^\n]*)/.exec(src)
  assert.ok(line, 'sendPipeline no longer computes `sentMode` — re-point this gate')
  assert.match(line[1], /isGeneralChat\(streamId\)/,
    'the sent mode is not gated on General: `' + line[1].trim() + '`')
})

// ── 2. the empty state ───────────────────────────────────────────────────────────

test("General's blank screen invites a question and never mentions an agent", () => {
  const src = chat('EmptyState.tsx')
  // The declaration may wrap onto its own line — matching only same-line consts silently
  // read HALF the copy, and a gate that reads half of what it judges is worse than none.
  // Either quote style: copy with an apostrophe in it ("you've") must be double-quoted, and
  // a gate that only reads single quotes stops reading the moment the words get natural.
  const copy = [...src.matchAll(/^const GENERAL_[A-Z_]+ =\s*\n?\s*(['"])(.*?)\1/gms)].map(m => m[2])
  assert.ok(copy.length >= 2,
    "EmptyState.tsx declares no GENERAL_* copy consts — General's words must be nameable "
    + 'so this gate can read them')
  for (const line of copy) {
    assert.doesNotMatch(line, /\bagents?\b/i,
      `General's blank screen says "${line}" — it is a plain chat, not an agent console`)
    assert.doesNotMatch(line, /\bplan\b|\breview\b/i, `General's blank screen arms a mode: "${line}"`)
  }
  // It must say what there is to ask about, and the answer is NOT just the code: chat also
  // reaches whatever the project has connected and whatever is uploaded (Ashwani, 2026-09-24,
  // on reading "Ask about this codebase" and saying the surface is wider than that).
  assert.ok(copy.some(l => /connect/i.test(l)),
    'the blank screen never mentions what this project has CONNECTED — it reads as narrower '
    + 'than the surface is')
  assert.ok(copy.some(l => /code|project/i.test(l)),
    'nothing on the blank screen says what there is to ask about')
})

test('the stream blank screen keeps the words it had', () => {
  assert.match(chat('EmptyState.tsx'), /What should the agents do\?/,
    "the stream's empty state lost its heading — only General changed")
})

// ── 3. extract + consul ──────────────────────────────────────────────────────────

test('Ask the consul and Extract tickets are a stream affordance only', () => {
  // The consul stays in the "+" menu; Extract tickets is a visible button beside Send
  // (composerActions.tsx). Each sits under its own nearest `!isGeneral &&` guard in the
  // toolbar, which is what decides whether General renders it.
  const card = chat('composerCard.tsx')
  for (const label of ["'Ask the consul'", '<ExtractTicketsButton']) {
    const at = card.indexOf(label)
    assert.notEqual(at, -1, `composerCard.tsx no longer offers "${label}" — a stream keeps both`)
    const guard = card.lastIndexOf('!isGeneral', at)
    assert.notEqual(guard, -1, `"${label}" is not scoped — General still renders it`)
    assert.ok(at - guard < 400, `"${label}" is too far from its !isGeneral guard to be inside it`)
  }
  assert.match(chat('composerActions.tsx'), /'Extract tickets'/,
    'the Extract tickets button lost its visible text')
})

test('General never renders the consul or extract status strings', () => {
  const shell = chat('shell.tsx')
  for (const line of ['Consul is deliberating', 'Extracting tickets']) {
    const at = shell.indexOf(line)
    assert.notEqual(at, -1, `ChatTab/shell.tsx no longer shows "${line}" — a stream keeps it`)
  }
  assert.match(shell, /\(councilLoading \|\| extracting\) && !isGeneral/,
    'the working strip does not scope the consul/extract states to a stream')
})

test('a stored consul card or ticket draft still renders — deleting a button broke no old turn', () => {
  // The transcript renders by message ROLE and knows nothing about which chat it is in.
  const src = chat('transcript.tsx')
  for (const role of ['dev-consul', 'ticket-draft']) {
    const at = src.indexOf(`'${role}'`)
    assert.notEqual(at, -1, `transcript.tsx no longer renders a stored ${role} message`)
  }
  assert.doesNotMatch(src, /\bisGeneral\b/,
    'the transcript gained a General gate — an old message must render wherever it was stored')
})

// ── 4. the Sources button ────────────────────────────────────────────────────────

test('the Sources button always renders, count and all', () => {
  const src = chat('SourcesPicker.tsx')
  assert.doesNotMatch(src, /sources\.length === 0\s*\)?\s*return null/,
    'the picker still hides itself when nothing is connected — that is precisely when the '
    + 'door to Integrations is the thing the person needs')
  assert.match(src, /\{selected\.length\}/, 'the count is gone from the trigger')
})

test('with nothing connected the popover makes the case, in the same frame, and offers the door', () => {
  // The placeholder used to be one flat line, `NO_SOURCES`. It said only what the person
  // already knew. It is now a headline + body + worked example (Ashwani 2026-09-24, on the
  // running app), so what this gate reads is the EMPTY_* copy block rather than that const.
  const src = chat('SourcesPicker.tsx')
  const copy = [...src.matchAll(/^const EMPTY_[A-Z_]+ =\s*(?:\n\s*)?(['"])([\s\S]*?)\1/gm)].map(m => m[2])
  assert.ok(copy.length >= 3,
    'SourcesPicker.tsx declares fewer than three EMPTY_* copy consts — the empty state is a '
    + 'headline, a body and an example, and each must be nameable so this gate can read it')
  for (const line of copy) {
    assert.doesNotMatch(line, /\bMCP\b/i, 'the offer names the protocol (R322)')
  }
  assert.ok(copy.some(l => /connect/i.test(l)), 'the offer does not say what is missing')
  // One frame: the placeholder sits inside the same PopoverContent as the "Answer using"
  // list, not in a second popover of its own (approved mockup).
  assert.equal((src.match(/<PopoverContent/g) ?? []).length, 1,
    'a second popover frame was invented — the placeholder belongs in the one that exists')
  assert.match(src, /onOpenIntegrations/, 'the popover offers no way to Integrations')
})

test('the door is a callback from the page that owns navigation, not a hand-rolled URL', () => {
  const picker = chat('SourcesPicker.tsx')
  assert.doesNotMatch(picker, /useNavigate|useSearchParams|window\.location/,
    'the picker pushes its own URL — DevToolsPage owns selectCapability')
  assert.match(chat('composerCard.tsx'), /onOpenIntegrations=\{onOpenIntegrations\}/,
    'composerCard.tsx does not hand the picker the callback')
  assert.match(read(join(PAGE, 'index.tsx')), /onOpenIntegrations: \(\) => selectCapability\('integrations'\)/,
    "DevToolsPage does not wire the chat pane's Integrations door to selectCapability")
  assert.match(read(join(PAGE, 'panes.tsx')), /onOpenIntegrations=\{onOpenIntegrations\}/,
    'the chat element never receives the callback')
})
