// AI CHAT IS A PLAIN CHAT. Building happens in a workstream.
//
// The chat answers questions from the code, whatever the project has connected and files a
// person uploads. It arms no mode and starts no work. The Sources button always renders:
// with nothing connected its popover offers the door to Integrations.
//
// SOURCE-TEXT assertions, because this app has no component runner (rulebook: vitest is
// apps/extension only) and these are exactly the wirings that go wrong silently.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const PAGE = join(here, '../src/pages/DevToolsPage')
const CHAT = join(PAGE, 'ChatTab')
const read = (p) => readFileSync(p, 'utf8')
const chat = (f) => read(join(CHAT, f))

// ── 1. the empty state ───────────────────────────────────────────────────────────

test("the blank screen invites a question and never mentions an agent", () => {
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

// ── 2. nothing to arm, nothing to start ──────────────────────────────────────────

test('the chat offers no mode, no consul and no ticket extraction', () => {
  const surfaces = ['composerCard.tsx', 'composerActions.tsx', 'composerModeRow.tsx', 'EmptyState.tsx', 'shell.tsx']
  for (const file of surfaces) {
    assert.doesNotMatch(chat(file), /the consul|Extract tickets|aria-label=\{`\$\{item\.label\} mode`\}/i,
      `${file} offers a build affordance — AI Chat answers questions and starts nothing`)
  }
  assert.doesNotMatch(chat('sendPipeline.ts'), /\bmode\b:/, 'a send carries a mode again')
})

// ── 3. the Sources button ────────────────────────────────────────────────────────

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
