import { useEffect, useState } from 'react'
import { Box } from '@varic/ui'
import { pickHints } from './modes'

// ─── The typing placeholder ───────────────────────────────────────────────────
// GENERAL chat's composer TYPES a few questions in turn — types, holds,
// deletes, next — so a person learns what this chat can be asked without being told
// (Ashwani 2026-09-24, "can we show typing effect?"). A blinking caret comes with it:
// without one, text appearing a character at a time reads as a rendering bug.
//
// A COMPONENT WITH LOCAL STATE, not a render function called from composerCard. That is
// the whole point of the file. A typing effect ticks every few tens of milliseconds, and
// state in composerCard would re-render the composer — the hot component on the busiest
// page — at that rate for the life of an idle screen. Here the re-render stops at this
// subtree: one line of text and a caret.
//
// STOPPED means SETTLED, never frozen mid-word. Focus, and prefers-reduced-motion, fill
// the current phrase out and leave it standing. Half a question under a live caret ("How
// many peo") reads as truncated copy; a whole one reads as the placeholder it is.
//
// The machine below is pure and exported so the timings and the wrap are tested for real
// (test/chat_ask_hints.test.mjs) — this app has no component runner.

/** ms. Unhurried on purpose: this is a hint, not a demo. */
const HINT_TIMING = { type: 45, hold: 1600, erase: 25, gap: 300, caret: 1000 }

const CARET = 'chat-hint-caret'

interface HintFrame {
  /** index into `phrases` */
  i: number
  /** characters of that phrase currently shown */
  len: number
  erasing: boolean
}

const HINT_START: HintFrame = { i: 0, len: 0, erasing: false }

/** The next frame and how long to wait before it. Typing → hold → erasing → gap → next. */
function hintStep(frame: HintFrame, phrases: string[]): { delay: number; next: HintFrame } {
  const full = phrases[frame.i].length
  if (!frame.erasing) {
    return frame.len < full
      ? { delay: HINT_TIMING.type, next: { ...frame, len: frame.len + 1 } }
      : { delay: HINT_TIMING.hold, next: { ...frame, erasing: true } }
  }
  return frame.len > 0
    ? { delay: HINT_TIMING.erase, next: { ...frame, len: frame.len - 1 } }
    : { delay: HINT_TIMING.gap, next: { i: (frame.i + 1) % phrases.length, len: 0, erasing: false } }
}

/** Where a stopped rotator rests: the phrase it was on, whole. */
function hintSettled(frame: HintFrame, phrases: string[]): HintFrame {
  return { i: frame.i, len: phrases[frame.i].length, erasing: false }
}

// Read in JS, not only in CSS: a media query cannot stop a setTimeout.
function prefersReducedMotion(): boolean {
  return typeof window !== 'undefined'
    && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
}

interface HintRotatorProps {
  /** The field is focused: settle on the current phrase, whole, and stop. */
  paused: boolean
}

function HintRotator({ paused }: HintRotatorProps) {
  // DRAWN ONCE PER MOUNT, never per render: a fresh draw on a re-render would swap the
  // question out from under someone halfway through reading it. A lazy initializer is what
  // makes "once" true — `useState(pickHints())` would call it on every render and throw the
  // result away, which looks identical until you profile it.
  const [phrases] = useState(() => pickHints())
  const [reduced] = useState(prefersReducedMotion)
  const [frame, setFrame] = useState<HintFrame>(HINT_START)
  const still = paused || reduced
  // The text is MOVING when the phrase is neither empty nor whole — i.e. mid-type or
  // mid-erase. The caret holds solid through that and blinks only while it stands still.
  const moving = !still && frame.len > 0 && frame.len < phrases[frame.i].length

  useEffect(() => {
    if (still) {
      const rest = hintSettled(frame, phrases)
      if (rest.len !== frame.len || rest.erasing !== frame.erasing) setFrame(rest)
      return
    }
    const { delay, next } = hintStep(frame, phrases)
    const timer = setTimeout(() => setFrame(next), delay)
    return () => clearTimeout(timer)
  }, [still, frame, phrases])

  return (
    // Overlaid on the textarea's own first line (its padding is 11px/14px) and
    // pointer-events-none, so the click, the caret and the drop surface are unchanged.
    // aria-hidden: the field is named by `aria-label="Chat message"` and its native
    // placeholder is empty while this paints, so a screen reader is never handed a string
    // that changes under it — least of all one character at a time.
    <Box position="absolute" top="11px" left="14px" right="14px" pointerEvents="none" aria-hidden="true">
      <style>{`
        @keyframes ${CARET} {
          0%, 49%   { opacity: 1; }
          50%, 100% { opacity: 0; }
        }
      `}</style>
      <Box
        as="span"
        display="block"
        fontFamily="body"
        fontSize="14px"
        lineHeight="1.55"
        color="fg.subtle"
        whiteSpace="pre"
        overflow="hidden"
        textOverflow="ellipsis"
      >
        {phrases[frame.i].slice(0, frame.len)}
        {!still && (
          <Box
            as="span"
            display="inline-block"
            w="1px"
            h="1.05em"
            ml="1px"
            verticalAlign="text-bottom"
            bg="fg.subtle"
            // SOLID WHILE THE TEXT IS MOVING, blinking only while the phrase stands
            // complete. A blink is a 50% duty cycle, so with it running during the type and
            // the erase, half of every partial frame renders as bare truncated text — "How
            // many peo" with nothing after it reads as broken copy, not as deleting. That is
            // exactly what it was reported as (Ashwani, 2026-09-24: "placeholder question
            // looks incomplete").
            animation={moving ? undefined : `${CARET} ${HINT_TIMING.caret}ms step-end infinite`}
            // Belt to the JS brace above: the caret is not rendered at all under reduced
            // motion, and would not blink if it were.
            css={{ '@media (prefers-reduced-motion: reduce)': { animation: 'none', display: 'none' } }}
          />
        )}
      </Box>
    </Box>
  )
}

export { HintRotator, hintStep, hintSettled, HINT_START, HINT_TIMING }
export type { HintFrame }
