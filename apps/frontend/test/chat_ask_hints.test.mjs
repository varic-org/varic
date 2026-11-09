// WHAT CAN I ASK? Three changes from Ashwani, 2026-09-24, watching General chat live.
//
// 1. The Sources popover's example was "Why did checkout 500 last night?" — a made-up
//    incident at a made-up company. It is now TWO real-shaped questions, one about the
//    CODE and one about the project's DATA, because the range is the point: someone who
//    reads one kind of question assumes that is all this chat does.
// 2. The composer gets a TYPING placeholder in GENERAL only — each question types in,
//    holds, deletes and the next one types. Three questions covering
//    the code, the project's data and its connected services. A stream keeps its own
//    placeholder: that surface is about building and says so.
// 3. The "+" menu is a stream's. In General its only item re-clicked the attach button
//    sitting beside it.
//
// SOURCE-TEXT assertions plus a real import of modes.ts, the same discipline as
// general_chat_plain.test.mjs: this app has no component runner (rulebook: vitest is
// apps/extension only), and these are the wirings that fail silently.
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
const CHAT = join(here, '../src/pages/DevToolsPage/ChatTab')
const chat = (f) => readFileSync(join(CHAT, f), 'utf8')

// modes.ts is a leaf but for its lucide icons (values in the roster rows) — swapped for
// markers so the module runs outside a bundler. The COPY is what is under test here, so
// it is imported and read, not regex-scraped.
const out = mkdtempSync(join(tmpdir(), 'chat-ask-hints-'))
const modesFile = join(out, 'modes.mjs')
writeFileSync(modesFile, transformSync(
  chat('modes.ts').replace(/^import .*@varic\/ui\/icons'.*$/m, 'const Brain = "Brain", ListChecks = "ListChecks";'),
  { loader: 'ts', format: 'esm' },
).code)
const { GENERAL_HINT_POOL, pickHints, STREAM_PLACEHOLDER, chatModes } = await import(modesFile)

// ── 1. the popover's examples ────────────────────────────────────────────────────

test('the popover shows two example questions, not one invented incident', () => {
  const src = chat('SourcesPicker.tsx')
  const examples = Object.fromEntries(
    [...src.matchAll(/^const (EMPTY_EXAMPLE[A-Z_]*) =\s*\n?\s*(['"])([\s\S]*?)\2/gm)].map(m => [m[1], m[3]]),
  )
  const lines = Object.values(examples)
  assert.equal(lines.length, 2,
    'the empty state must name exactly two example questions — one shows the range, three is a menu; '
    + `found ${lines.length}: ${lines.join(' / ')}`)
  for (const [name, line] of Object.entries(examples)) {
    assert.doesNotMatch(line, /checkout|\b500\b/i,
      `${name} still tells someone else's incident story ("${line}") — the example must be generic`)
    assert.doesNotMatch(line, /\bMCP\b/i, `${name} names the protocol (R322)`)
    assert.match(line, /\?/, `${name} is not a question a person would type: "${line}"`)
  }
  // The RANGE is the whole reason there are two: one asks about the code, one is analytic.
  assert.ok(lines.some(l => /\bedit\b|\brole\b|\bcode\b|\bwhere\b|\bwhich\b/i.test(l)),
    'neither example asks a question about the code')
  assert.ok(lines.some(l => /how many|how much|\bcount\b|\busers?\b|\bpeople\b|last (month|week)/i.test(l)),
    'neither example asks an analytic question about the project\'s data — a reader learns '
    + 'this chat only reads code')
  // Both sit in the ONE quiet block the approved empty state already had.
  const block = src.indexOf('bg="bg.subtle"')
  assert.notEqual(block, -1, 'the example block lost its bg.subtle frame')
  for (const name of Object.keys(examples)) {
    assert.ok(src.indexOf(`{${name}}`) > block, `${name} is not rendered inside the example block`)
  }
})

// ── 2. the typing placeholder ────────────────────────────────────────────────────

// composerHint.tsx is stubbed the way modes.ts is — @varic/ui and react swapped for
// markers — so its PURE parts (the state machine, the settle, the timings) can be driven
// for real. The component itself is never rendered: this app has no component runner
// (rulebook: vitest is apps/extension only), so the wiring stays source-text.
const hintFile = join(out, 'composerHint.mjs')
writeFileSync(hintFile, transformSync(
  chat('composerHint.tsx')
    .replace(/^import .*'@varic\/ui'.*$/m, 'const Box = "Box";')
    .replace(/^import .*'react'.*$/m, 'const useState = () => {}, useEffect = () => {};')
    // It now draws its own phrases from modes.ts. That module is written beside this one in
    // the same temp dir, so the relative import resolves — do NOT stub it away, the draw is
    // part of what this file drives.
    .replace(/from '\.\/modes'/, `from ${JSON.stringify(modesFile)}`),
  { loader: 'tsx', format: 'esm' },
).code)
const { hintStep, hintSettled, HINT_START, HINT_TIMING } = await import(hintFile)

test('the hint phrases are named copy, and there is a POOL of them', () => {
  assert.ok(Array.isArray(GENERAL_HINT_POOL), 'modes.ts exports no GENERAL_HINT_POOL')
  // A pool, not a script: three fixed questions become wallpaper and read as "these are the
  // three things it does" (Ashwani, 2026-09-24).
  assert.ok(GENERAL_HINT_POOL.length >= 10,
    `the pool holds ${GENERAL_HINT_POOL.length} questions — too few to feel drawn rather than scripted`)
  assert.equal(new Set(GENERAL_HINT_POOL).size, GENERAL_HINT_POOL.length, 'the pool repeats a question')
  for (const line of GENERAL_HINT_POOL) {
    assert.equal(typeof line, 'string')
    assert.match(line, /\?$/, `a placeholder hint is not a question: "${line}"`)
    assert.doesNotMatch(line, /\bMCP\b/i, `a hint names the protocol (R322): "${line}"`)
    assert.ok(line.length <= 46, `"${line}" is too long for a 14px placeholder line`)
  }
  // The typing effect is driven off the list, so the copy can grow or shrink on its own —
  // the old cross-fade keyframes were cut for exactly three and had to move with it.
  assert.match(chat('composerHint.tsx'), /phrases\.length/,
    'the rotator hard-codes the phrase count instead of reading the list')
  // The product says ONE thing in both places: the popover's two questions are echoed here.
  const picker = chat('SourcesPicker.tsx')
  const echoed = GENERAL_HINT_POOL.filter(l => picker.includes(l.replace(/\?$/, '')))
  assert.ok(echoed.length >= 2,
    'the composer hints and the popover examples are two different sets of words for one claim')
})

test('a phrase types in, holds, deletes, and the next one types', () => {
  const P = GENERAL_HINT_POOL
  assert.deepEqual(HINT_START, { i: 0, len: 0, erasing: false },
    'the effect does not start empty on the first phrase')
  let frame = HINT_START
  for (let n = 1; n <= P[0].length; n++) {
    const s = hintStep(frame, P)
    assert.equal(s.delay, HINT_TIMING.type, `character ${n} is not typed at the typing cadence`)
    assert.equal(s.next.len, n, 'typing does not advance exactly one character a tick')
    assert.equal(s.next.i, 0)
    frame = s.next
  }
  let s = hintStep(frame, P)
  assert.equal(s.delay, HINT_TIMING.hold, 'the finished phrase is not held before it is deleted')
  assert.equal(s.next.len, P[0].length, 'the hold is not at full length')
  assert.equal(s.next.erasing, true)
  frame = s.next
  for (let n = P[0].length - 1; n >= 0; n--) {
    s = hintStep(frame, P)
    assert.equal(s.delay, HINT_TIMING.erase, 'deleting does not run on its own cadence')
    assert.equal(s.next.len, n, 'deleting does not retract exactly one character a tick')
    frame = s.next
  }
  s = hintStep(frame, P)
  assert.equal(s.delay, HINT_TIMING.gap, 'the next phrase starts with no beat between them')
  assert.deepEqual(s.next, { i: 1, len: 0, erasing: false }, 'the SECOND phrase does not follow the first')
  assert.equal(hintStep({ i: P.length - 1, len: 0, erasing: true }, P).next.i, 0,
    'the last phrase does not wrap back to the first — the rotation stops dead')
})

test('the feel is a hint, not a demo', () => {
  assert.ok(HINT_TIMING.type >= 30 && HINT_TIMING.type <= 70,
    `typing at ${HINT_TIMING.type}ms a character reads as a demo, not a placeholder`)
  assert.ok(HINT_TIMING.erase > 0 && HINT_TIMING.erase < HINT_TIMING.type,
    'deleting is not quicker than typing — a slow delete is dead air')
  assert.ok(HINT_TIMING.hold >= 1200,
    `${HINT_TIMING.hold}ms is not long enough to read the whole question`)
  assert.ok(HINT_TIMING.gap >= 150 && HINT_TIMING.gap <= 800,
    'the beat between phrases is a stutter or a stall')
  assert.ok(HINT_TIMING.caret >= 700 && HINT_TIMING.caret <= 1400,
    'the caret blink is not on a ~1s cycle')
})

test('a caret sells it — without one the typing reads as a rendering bug', () => {
  const hint = chat('composerHint.tsx')
  assert.match(hint, /@keyframes/, 'the caret does not blink')
  assert.match(hint, /HINT_TIMING\.caret/, 'the blink is not driven by the named caret cadence')
})

test('the rotation is General\'s — a stream keeps the placeholder it had', () => {
  assert.match(STREAM_PLACEHOLDER, /plan, build, review/,
    "the stream composer lost its own placeholder — only General changed")
  const card = chat('composerCard.tsx')
  const line = /const rotateHints = ([^\n]*)/.exec(card)
  assert.ok(line, 'composerCard.tsx no longer computes `rotateHints` — re-point this gate')
  assert.match(line[1], /isGeneral/, `the rotation is not scoped to General: ${line[1].trim()}`)
  assert.match(card, /STREAM_PLACEHOLDER/, 'the stream placeholder is not the named const')
})

test('it stops the moment it is not a placeholder: a draft, a lock, a stream', () => {
  const line = /const rotateHints = ([^\n]*)/.exec(chat('composerCard.tsx'))[1]
  assert.match(line, /!input/, 'the phrases keep typing under typed text')
  assert.match(line, /!loading/, 'the phrases keep typing while a turn is streaming / the composer is locked')
})

test('focus settles to the WHOLE phrase — it never freezes mid-word', () => {
  const P = GENERAL_HINT_POOL
  // Half a question left under a live caret ("How many peo") reads as truncated copy, not
  // as a paused animation — so a stop completes the phrase it was typing.
  assert.deepEqual(hintSettled({ i: 1, len: 4, erasing: false }, P), { i: 1, len: P[1].length, erasing: false })
  assert.deepEqual(hintSettled({ i: 2, len: 9, erasing: true }, P), { i: 2, len: P[2].length, erasing: false },
    'a phrase caught mid-DELETE settles to a fragment — it must fill back out')
  const hint = chat('composerHint.tsx')
  assert.match(hint, /paused/, 'the focused state no longer reaches the rotator')
  assert.match(hint, /hintSettled/, 'the stopped branch does not settle the phrase')
})

test('reduced motion shows the first phrase, complete, and never moves', () => {
  const P = GENERAL_HINT_POOL
  assert.deepEqual(hintSettled(HINT_START, P), { i: 0, len: P[0].length, erasing: false },
    'reduced motion shows a blank or half-typed field instead of the FIRST phrase, whole')
  const hint = chat('composerHint.tsx')
  // A CSS media query does nothing to a timer: the effect has to read it in JS too.
  assert.match(hint, /matchMedia\?\.\('\(prefers-reduced-motion: reduce\)'\)/,
    'prefers-reduced-motion is only a stylesheet rule here — it cannot stop a setTimeout')
  const still = /const still = ([^\n]*)/.exec(hint)
  assert.ok(still, 'the rotator no longer names one stop condition — re-point this gate')
  assert.match(still[1], /paused/, `focus is not a stop condition: ${still[1].trim()}`)
  assert.match(still[1], /reduced/, `reduced motion is not a stop condition: ${still[1].trim()}`)
})

test('every timer is cleared — on unmount and the moment a stop condition fires', () => {
  const hint = chat('composerHint.tsx')
  assert.doesNotMatch(hint, /setInterval\s*\(/,
    'a setInterval survives a stop condition unless something clears it; the chain is a per-step setTimeout')
  assert.match(hint, /return \(\) => clearTimeout\(/,
    'the scheduled timer is never cleared — a stray timer in a chat composer is a battery bug nobody attributes')
  const effect = /useEffect\(\(\) => \{([\s\S]*?)\n {2}\}, \[/.exec(hint)
  assert.ok(effect, 'the rotator no longer drives itself from one useEffect — re-point this gate')
  const body = effect[1]
  const stop = body.indexOf('if (still)')
  const timer = body.indexOf('setTimeout(')
  assert.ok(stop !== -1, 'the effect does not check the stop condition at all')
  assert.ok(stop < timer, 'the stop condition is checked after the next tick is already scheduled')
  assert.match(body.slice(stop, timer), /\breturn\b/,
    'the stopped branch falls through and schedules another tick anyway')
})

test('the ticking state lives in the rotator, not the composer', () => {
  const hint = chat('composerHint.tsx')
  assert.match(hint, /function HintRotator/,
    'the rotator is not a component — a render function puts the tick in the composer\'s own state')
  assert.match(hint, /useState/, 'the rotator holds no local state')
  const card = chat('composerCard.tsx')
  assert.match(card, /<HintRotator/, 'the composer does not render the rotator as a component')
  assert.doesNotMatch(card, /renderHintRotator/, 'the old render function is still called')
  for (const churn of ['useState', 'useEffect', 'setTimeout', 'setInterval']) {
    assert.doesNotMatch(card, new RegExp(`\\b${churn}\\s*\\(`),
      `composerCard.tsx ticks (${churn}) — a tick there re-renders the whole composer, and the `
      + 'transcript siblings with it, every few tens of milliseconds on an idle screen')
  }
})

test('a screen reader is never read the moving string', () => {
  const hint = chat('composerHint.tsx')
  assert.match(hint, /aria-hidden/, 'the typing phrases are exposed to assistive tech')
  assert.doesNotMatch(hint, /aria-live/, 'the typing phrases are announced character by character')
  const card = chat('composerHint.tsx') + chat('composerCard.tsx')
  assert.match(card, /aria-label="Chat message"/, 'the field lost the accessible name the hint relies on')
  // While the overlay paints, the native placeholder attribute is EMPTY — otherwise the
  // field would carry one string while showing another. Stopped, it falls back to a real hint.
  assert.match(chat('composerCard.tsx'), /placeholder=\{[\s\S]{0,200}rotateHints \? ''/,
    'the native placeholder is not emptied while the overlay paints — two strings, one field')
  // The fallback is a STATIC line, not the pool's first question: the hints run only on an
  // empty chat, so once a conversation is under way this is the placeholder a person sees
  // beside their own thread (Ashwani, 2026-09-24).
  assert.match(chat('composerCard.tsx'), /isGeneral \? GENERAL_PLACEHOLDER/,
    'a stopped General composer goes blank instead of falling back to a real hint')
  assert.match(chat('composerCard.tsx'), /rotateHints = isGeneral && chatEmpty/,
    'the typing hints are not gated on an empty chat — they run beside a live conversation')
})

// ── 3. the "+" menu ──────────────────────────────────────────────────────────────

test('the "+" menu is a stream\'s — in General its only item re-clicked the attach button', () => {
  const card = chat('composerCard.tsx')
  const at = card.indexOf('More composer actions')
  assert.notEqual(at, -1, 'the "+" trigger is gone entirely — a stream still needs it')
  const guard = card.lastIndexOf('{!isGeneral && (', at)
  assert.notEqual(guard, -1, 'the "+" menu is not scoped to a stream — General renders it again')
  assert.ok(at - guard < 900, 'the "+" trigger is too far from its !isGeneral guard to be inside it')
  assert.doesNotMatch(card, /\(showAttach \|\| !isGeneral\)/,
    'the old guard survives: General still shows a menu whose one item is the button beside it')
})

test('General keeps the attach button — the capability did not leave with the menu', () => {
  const card = chat('composerCard.tsx')
  const at = card.indexOf('aria-label="Attach files"')
  assert.notEqual(at, -1, 'the attach FileButton is gone')
  const guard = card.lastIndexOf('{showAttach && (', at)
  assert.notEqual(guard, -1, 'the attach button is no longer rendered on its own showAttach guard')
  assert.ok(card.slice(guard, at).indexOf('isGeneral') === -1,
    'the attach button picked up a General gate — attaching works in both chats')
  // The menu's proxy item and the ref it clicks stay whole for the stream path.
  assert.match(card, /attachWrapRef\.current\?\.querySelector\('button'\)\?\.click\(\)/,
    'the stream menu no longer proxies to the attach button')
})


// ── the draw ─────────────────────────────────────────────────────────────────────

test('a draw takes distinct questions, one from each group, and is stable per call', () => {
  const seq = [0.1, 0.9, 0.4, 0.6, 0.2]
  let i = 0
  const rand = () => seq[i++ % seq.length]
  const drawn = pickHints(3, rand)
  assert.equal(drawn.length, 3, 'a draw of three did not return three')
  assert.equal(new Set(drawn).size, 3, 'a draw repeated a question')
  for (const q of drawn) assert.ok(GENERAL_HINT_POOL.includes(q), `${q} is not in the pool`)
  // One per group is what stops a draw being three code questions, which would teach the
  // same narrow thing the fixed three did.
  const groupOf = q => {
    const at = GENERAL_HINT_POOL.indexOf(q)
    return at < 6 ? 'code' : at < 11 ? 'data' : 'services'
  }
  assert.equal(new Set(drawn.map(groupOf)).size, 3,
    `all three came from ${[...new Set(drawn.map(groupOf))].join('/')} — the draw must span the range`)
})

test('the rotator draws once per MOUNT, not once per render', () => {
  // `useState(pickHints())` would call it every render and throw the result away — identical
  // on screen until a re-render swaps the question out from under a reader mid-sentence.
  assert.match(chat('composerHint.tsx'), /useState\(\(\) => pickHints\(\)\)/,
    'the phrase draw is not behind a lazy useState initializer')
})

// ── the mode roster ──────────────────────────────────────────────────────────────

// Review reads the Changes pane's own diff on the backend, for a project on this computer
// and for a cloud project alike, so WHERE the project runs is not an input to the roster.
// A chip that depended on it would hide a mode the server runs.
test('the roster offers Plan and Review in every workstream chat and nothing in General', () => {
  const model = { modelName: 'Sonnet', modelRuntime: 'claude' }
  const inAStream = chatModes({ isGeneral: false, ...model })
  assert.deepEqual(inAStream.map(c => c.mode), ['plan', 'review'],
    'a workstream chat must offer Plan and Review with no local/cloud input')
  assert.ok(inAStream.every(c => c.armable), 'both chips are armable in a workstream chat')
  assert.deepEqual(chatModes({ isGeneral: true, ...model }), [], 'General offers no mode')
  assert.doesNotMatch(chat('modes.ts'), /isLocal/,
    'the roster reads where the project runs again — Review is offered on cloud too')
})
