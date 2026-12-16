// EXTRACT TICKETS IS A VISIBLE BUTTON IN A WORKSTREAM CHAT, NOT A "+" MENU ITEM.
//
// It is how a workstream conversation becomes work, and inside the "+" menu nobody found it.
// It now sits beside Send with its full text, leads (solid) when it is the obvious next step,
// and a one-time tip plus the stream's empty screen say when to press it. General still
// offers none of it (isGeneralChat stays the one predicate).
//
// SOURCE-TEXT assertions, like general_chat_plain.test.mjs: this app has no component runner
// (rulebook: vitest is apps/extension only) and these are wirings that go wrong silently.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const CHAT = join(here, '../src/pages/DevToolsPage/ChatTab')
const chat = (f) => readFileSync(join(CHAT, f), 'utf8')

test('Extract tickets left the "+" menu; the menu keeps attach and the consul', () => {
  const card = chat('composerCard.tsx')
  const menu = card.slice(card.indexOf('<Menu>'), card.indexOf('</Menu>'))
  assert.ok(menu.length > 0, 'the "+" menu is gone — a stream still needs it')
  assert.doesNotMatch(menu, /Extract|handleExtractTickets/, 'Extract tickets is still a "+" menu item')
  assert.match(menu, /Attach file…/)
  assert.match(menu, /'Ask the consul'/)
  assert.match(menu, /aria-busy=\{councilLoading\}/, 'the "+" spinner still covers extracting')
  assert.doesNotMatch(card, /Extracting tickets…/, 'the inline toolbar status still names extracting')
})

test('the button sits in the right group before Send, and only in a stream', () => {
  const card = chat('composerCard.tsx')
  const at = card.indexOf('<ExtractTicketsButton')
  assert.ok(at > card.indexOf('</Menu>'), 'the button is not outside the "+" menu')
  assert.ok(at < card.indexOf('renderSendControl('), 'the button does not come before Send/Stop')
  const guard = card.lastIndexOf('{!isGeneral && (', at)
  assert.notEqual(guard, -1, 'the button is not scoped to a stream — General renders it')
  assert.ok(at - guard < 60, 'the button is too far from its !isGeneral guard to be inside it')
})

test('its name stays distinct from the plan pane, and unavailable stays focusable', () => {
  const src = chat('composerActions.tsx')
  assert.match(src, /aria-label="Extract tickets from this conversation"/)
  assert.match(src, /aria-disabled=\{!available \|\| undefined\}/)
  assert.match(src, /onClick=\{\(\) => \{ if \(available\) \{ markExtractTipSeen\(\); handleExtractTickets\(\) \} \}\}/)
  assert.doesNotMatch(src.slice(src.indexOf('function ExtractTicketsButton')), /[^-]disabled=\{/,
    'HTML-disabled takes no hover or focus, so the tooltip saying why would be unreachable')
  assert.match(src, /const available = !!conversationId && hasExchange && !loading && !extracting/)
  assert.match(src, /const strong = available && !canSend && !alreadyExtracted/)
  assert.match(src, /variant=\{strong \? 'solid' : 'outline'\}/)
  for (const tip of [
    'Chat first: tickets come from this conversation',
    'Available when the reply finishes',
    'Turn this conversation into tickets you review',
  ]) assert.ok(src.includes(`'${tip}'`), `tooltip "${tip}" is gone`)
  assert.match(src, /'Extracting…'/)
})

test('ChatTab decides: an unbuilt plan opens, otherwise the conversation is extracted', () => {
  const src = chat('index.tsx')
  assert.match(src, /const hasExchange = lastReply >= 0/)
  assert.match(src, /m\.role === 'ticket-draft' \|\| m\.role === 'success'/,
    'alreadyExtracted no longer reads a draft or created tickets after the latest reply')
  assert.match(src, /!plansBuilt\?\.get\(replyPlan\.id\)\?\.length/)
  assert.match(src, /handleExtractTickets: extractOrOpenPlan/)
})

test('the coach is a one-time, per-device tip on the button', () => {
  const coach = chat('ExtractCoach.tsx')
  assert.match(coach, /'varic\.chat\.extractCoachSeen'/)
  assert.match(coach, /localStorage\.setItem\(KEY/)
  assert.match(coach, /Turn this chat into work/)
  assert.match(coach, />Got it</)
  assert.match(chat('composerActions.tsx'), /if \(available\) \{ markExtractTipSeen\(\); handleExtractTickets\(\) \}/,
    'pressing Extract tickets does not retire the tip')
})

test('a stream\'s empty screen names the three steps; General does not', () => {
  const src = chat('EmptyState.tsx')
  assert.match(src, /\['Talk it through', 'Extract tickets', 'Review them, then build'\]/)
  const at = src.indexOf('as="ol"')
  assert.notEqual(at, -1, 'the steps are not an ordered list')
  const guard = src.lastIndexOf('{!isGeneral', at)
  assert.ok(guard !== -1 && at - guard < 80, 'the steps are not scoped to a stream')
})

test('a stopped or empty assistant row is not a finished reply; the coach waits for a usable button', () => {
  const idx = chat('index.tsx')
  assert.match(idx, /m\.content\?\.trim\(\) && !m\.trace\?\.stopped/, 'a stopped turn would count as a reply')
  const src = chat('composerActions.tsx')
  assert.match(chat('composerCard.tsx'),
    /<ExtractCoach show=\{!isGeneral && !!conversationId && hasExchange && !loading && !extracting\} \/>/,
    'the tip can show while the button is unavailable, or in General')
  assert.match(src, /opensPlan \? 'Opens the plan/, 'the plan route has no tooltip of its own')
})

test('a failed extract shows its error after the transcript, never in place of it', () => {
  const actions = readFileSync(join(here, '../src/pages/DevToolsPage/chatActions.ts'), 'utf8')
  assert.match(actions, /bb\.extractError = error/)
  assert.doesNotMatch(actions, /bb\.messages = \[\.\.\.bb\.messages, \{ role: 'error'/,
    'an extract error in buffer.messages makes the buffer win and hides the server transcript')
  assert.match(chat('index.tsx'), /buffer\?\.extractError\s*\n?\s*\? \[\.\.\.withDraft, \{ role: 'error'/)
  assert.match(chat('sendPipeline.ts'), /last\.role !== 'error' \|\| last\.fromExtract\) return null/,
    'an extract error offers Retry, which would resend the chat message instead')
})

test('the tip is a plain box in the composer, never a popover (menus and dialogs share that stack)', () => {
  const src = chat('ExtractCoach.tsx')
  assert.doesNotMatch(src, /Popover/, 'a popover tip closed the Workstream options menu and its Discard dialog in CI')
  assert.match(src, /role="note"/)
  const card = chat('composerCard.tsx')
  assert.ok(card.indexOf('<ExtractCoach') < card.indexOf('Toolbar strip'), 'the tip is not above the toolbar')
})
