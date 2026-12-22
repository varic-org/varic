// AI Chat is its own rail item AND a project's landing page; Workstreams is the other rail
// item. Three things have to be true at once, and none of them is visible in a screenshot:
//
//   1. `chat` and `streams` are the first two CAPABILITIES, both reachable by address, both
//      labelled and iconed.
//   2. No params in a PROJECT lands on CHAT — `capabilityTab`'s fallback is 'chat'. The
//      workspace's landing is decided by its project count (workspace_shell.test.mjs).
//   3. The chat pane is mounted under the chat capability and starts no workstream.
//
// tabs.ts is a react-free leaf: it is transpiled and RUN (spreads evaluate). Point 3 is a
// SOURCE-TEXT assertion: the pages are React components and this app has no component
// runner (rulebook: vitest is apps/extension only).
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const PAGE = join(here, '../src/pages/DevToolsPage')
const read = (rel) => readFileSync(join(PAGE, rel), 'utf8')

const out = mkdtempSync(join(tmpdir(), 'chat-landing-'))
const tabsFile = join(out, 'tabs.mjs')
writeFileSync(tabsFile, transformSync(read('tabs.ts'), { loader: 'ts', format: 'esm' }).code)
const { CAPABILITIES, REACHABLE_TABS, TAB_LABELS } = await import(tabsFile)

const NAV = read('navigation.ts')
const ICONS = read('tabIcons.tsx')
const PANELS = read('capabilityPanels.tsx')
const CHAT_TAB = readdirSync(join(PAGE, 'ChatTab'))
  .filter(f => /\.tsx?$/.test(f))
  .map(f => [f, read(join('ChatTab', f))])

// ── the rail ─────────────────────────────────────────────────────────────────────

test('Chat is the first rail item and Streams the second', () => {
  assert.deepEqual(CAPABILITIES.slice(0, 2), ['chat', 'streams'])
})

test('?tab=chat and ?tab=streams both resolve — neither falls back to Knowledge', () => {
  assert.ok(REACHABLE_TABS.includes('chat'), 'chat is not reachable by address')
  assert.ok(REACHABLE_TABS.includes('streams'), 'streams is not reachable by address')
})

test('both rail items carry a label and an icon', () => {
  assert.equal(TAB_LABELS.chat, 'AI Chat')
  assert.equal(TAB_LABELS.streams, 'Workstreams')
  assert.match(ICONS, /\bchat:\s*\w+Icon\b/, 'TAB_ICONS has no chat entry')
  assert.match(ICONS, /\bstreams:\s*\w+Icon\b/, 'TAB_ICONS has no streams entry')
})

// ── the landing ──────────────────────────────────────────────────────────────────

test('no tab lands on Chat, not Knowledge, whenever the address is not the workspace landing', () => {
  assert.match(
    NAV,
    /const capabilityTab: Tab = onProjectList \? 'projects'\s*:\s*tabsFor\(projectId\)\.includes\(rawTab as Tab\) \? \(rawTab as Tab\)\s*:\s*'chat'/,
    "capabilityTab's fallback is not 'chat' — an address with no tab opens the wrong page",
  )
})

// ── the chat pane ────────────────────────────────────────────────────────────────

test('the Chat page mounts the chat pane, and the pane starts no workstream', () => {
  assert.match(PANELS, /tab === 'chat' && \(/, 'the shell mounts nothing for the chat capability')
  // The chat creates nothing: a workstream is started from the Workstreams page.
  for (const [file, src] of CHAT_TAB) {
    assert.ok(!src.includes('Start a stream from this'), `${file} still offers promote`)
    assert.doesNotMatch(src, /\bpromoteOpen\b|\bhandleStartStream\b|\bhandlePromoteToStream\b/,
      `${file} still carries promote state`)
  }
})
