// General chat is its own rail item AND a project's landing page; Streams is the other rail item
// (docs/private/GENERAL_CHAT_SPLIT_PLAN.md Phase 1 — R407 proposal). Four things have to be
// true at once, and none of them is visible in a screenshot:
//
//   1. `chat` and `streams` are the first two CAPABILITIES, both reachable by address, both
//      labelled and iconed. `chat` was a dead `Tab` value: `?tab=chat` fell back to Knowledge.
//   2. No params in a PROJECT lands on CHAT — `capabilityTab`'s fallback is 'chat', not
//      'knowledge'. The workspace's landing is decided by its project count (R556,
//      workspace_shell.test.mjs).
//   3. `?stream=general` deep links (Home cards, pinned chips, support replies) REDIRECT to
//      the Chat tab carrying `conv`; `?stream=<id>` is untouched. Same shape and same reason
//      as `legacyServerSectionRedirect` (models_tab_route.test.mjs).
//   4. General conversations belong to the Chat page — the Streams page (today's Home) no
//      longer fetches or renders them — and "Start a stream from this" (promote) LEAVES the
//      chat pane: General chat is read-only and creates nothing (Ashwani, 2026-09-23);
//      promote stays reachable only inside a stream.
//
// tabs.ts is a react-free leaf: it is transpiled and RUN (spreads evaluate). The redirect is
// lifted out of navigation.ts and RUN. Points 4 are SOURCE-TEXT assertions: the pages are
// React components and this app has no component runner (rulebook: vitest is apps/extension
// only), so the cheapest honest check is that the Streams page no longer names the general
// lane and the shell mounts the chat pane under the chat capability.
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
const HOME = read('Home/index.tsx')
const CHAT_TAB = readdirSync(join(PAGE, 'ChatTab'))
  .filter(f => /\.tsx?$/.test(f))
  .map(f => [f, read(join('ChatTab', f))])

/** The whole declaration of `function <name>`, type-stripped (models_tab_route.test.mjs). */
const functionNamed = (src, name) => {
  const at = src.indexOf(`function ${name}`)
  assert.notEqual(at, -1, `navigation.ts does not declare ${name} — ?stream=general deep links `
    + 'open a room that no longer exists instead of the Chat tab')
  let i = src.indexOf('{', at)
  let depth = 0
  for (; i < src.length; i++) {
    if (src[i] === '{') depth++
    else if (src[i] === '}' && --depth === 0) break
  }
  return transformSync(src.slice(at, i + 1), { loader: 'ts' }).code
}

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

// ── ?stream=general → ?tab=chat ──────────────────────────────────────────────────

// Lifted INSIDE each test rather than at module scope, so a missing function fails the
// three tests that need it by name instead of aborting the file after the sixth.
const redirect = (qs) => {
  const generalStreamRedirect = new Function(
    `${functionNamed(NAV, 'generalStreamRedirect')}; return generalStreamRedirect`,
  )()
  const next = generalStreamRedirect(new URLSearchParams(qs))
  return next === null ? null : Object.fromEntries(next)
}

test('?stream=general redirects to the Chat tab, carrying the conversation', () => {
  const next = redirect('stream=general&conv=abc&project_id=3')
  assert.ok(next, 'the general room deep link was not redirected')
  assert.equal(next.tab, 'chat')
  assert.equal(next.conv, 'abc')
  assert.equal(next.project_id, '3')
  assert.equal(next.stream, undefined, 'stream must be dropped — chat is not a room')
})

test('?stream=<id> and every other address are untouched', () => {
  assert.equal(redirect('stream=7'), null)
  assert.equal(redirect('stream=7&sview=board'), null)
  assert.equal(redirect('tab=chat'), null)
  assert.equal(redirect('tab=streams'), null)
  assert.equal(redirect(''), null)
})

test('the navigation effect still applies it — the function is not orphaned', () => {
  assert.match(NAV, /generalStreamRedirect\(searchParams\)/)
})

// ── which page owns General conversations ────────────────────────────────────────

test('General conversations are listed on the Chat page, not the Streams page', () => {
  // Today's Home fetches the general lane (`load(null)`) and renders the pinned chips +
  // omnibox. As the Streams page it must do neither: those move with the chat pane.
  assert.doesNotMatch(HOME, /load\(null\)/, 'the Streams page still fetches General conversations')
  assert.doesNotMatch(HOME, /PinnedChips/, 'the Streams page still renders General chats')
  assert.doesNotMatch(HOME, /Omnibox/, 'the Streams page still owns the composer')
})

test('the Chat page mounts the chat pane, and the pane no longer offers "Start a stream from this"', () => {
  assert.match(PANELS, /tab === 'chat' && \(/, 'the shell mounts nothing for the chat capability')
  // General chat creates nothing: no promote button, no promote dialog, no promote state
  // anywhere in the chat pane's family. A stream is started from the Streams page.
  for (const [file, src] of CHAT_TAB) {
    assert.ok(!src.includes('Start a stream from this'), `${file} still offers promote`)
    assert.doesNotMatch(src, /\bpromoteOpen\b|\bhandleStartStream\b|\bhandlePromoteToStream\b/,
      `${file} still carries promote state`)
  }
})
