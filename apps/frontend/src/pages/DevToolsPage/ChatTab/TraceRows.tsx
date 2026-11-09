import { useState, useRef, useLayoutEffect, useId } from 'react'
import { Box, Flex, Text, Button } from '@varic/ui'
import { ChevronRight, TriangleAlert, X } from '@varic/ui/icons'
import type { TraceEvent, TraceStep } from './types'
import { traceStepCount } from './trace'
import { NO_MOTION_TRANSITION, MountReveal } from './TraceReveal'

// ─── The trace's rows ─────────────────────────────────────────────────────────
// Everything the timeline is BUILT from — the runtime chrome, the bullets, the step
// row and its detail panel, the narration block, the cap notice, the round grouping
// and the pinch row. Split out of TurnTrace.tsx, which now holds the timeline that
// arranges them.
//
// These are real COMPONENTS, not render functions, and they were already components
// before the split: `<StepRow …>` names the same module-level function it always did,
// so the element tree, and every panel's open state inside it, is untouched.

// Round pinching thresholds: completed rounds condense once a 3rd round
// exists, or past this many step rows (the current round always renders full).
const PINCH_STEP_THRESHOLD = 14
const PINCH_ROUND_THRESHOLD = 2
const PINCH_NARRATION_CHARS = 60
// Narration mass budget: non-live rounds clamp to 3 lines.
const NARRATION_CLAMP_LINES = 3

// THE one live signal per streaming turn lives in the HEADER's accordion-icon
// slot (the "two beats" brand loader, which replaced the plain arc spinner):
// the mini Varic mark writes itself glyph by glyph for the
// whole streaming phase, and the chevron takes the exact same fixed slot at
// the terminal frame. VaricLoader is a @varic/ui common component now
// (promoted 2026-08-15 — desktop boot screen + preview waits are coming
// consumers); it is fully self-contained, keyframes included.

// The runtime chrome: 'claude' earns the filled bullet + detail chevrons;
// everything else claims NOTHING — hollow bullets, no footnote, a chevron only
// where a detail frame actually arrived (direct evidence beats the stamp). A GPT
// or Gemini chat turn runs over HTTP, so there is no CLI to describe: the
// "Codex reports…" footnotes named one that never ran.
type TraceChrome = 'claude' | 'unknown'

function traceChrome(runtime?: string): TraceChrome {
  return runtime === 'claude' ? 'claude' : 'unknown'
}

function StepBullet({ chrome, failed }: { chrome: TraceChrome; failed: boolean }) {
  if (failed) {
    return (
      <Box as="span" display="inline-flex" color="danger.solid" flexShrink={0} aria-hidden="true">
        <X size={10} />
      </Box>
    )
  }
  const filled = chrome === 'claude'
  return (
    <Box
      as="span"
      w="4px"
      h="4px"
      borderRadius="50%"
      flexShrink={0}
      aria-hidden="true"
      // Hollow ring for anything but a known claude turn: no filled-bullet claim.
      bg={filled ? 'fg.muted' : 'transparent'}
      border={filled ? 'none' : '1px solid'}
      borderColor={filled ? undefined : 'fg.muted'}
    />
  )
}

// Detail panel body: FULL height, every content kind — matched lines and
// thinking text alike. There is no nested vertical scroller anywhere in the
// trace; natural page scroll owns everything.
// pre-wrap means long lines wrap, so there is no horizontal overflow either. No
// Copy button — the text stays selectable.
function StepDetailPanel({ id, text }: { id: string; text: string }) {
  return (
    <Box
      id={id}
      ml="18px"
      bg="bg.subtle"
      border="1px solid"
      borderColor="border.subtle"
      borderRadius="md"
      px="10px"
      py="8px"
    >
      <Box
        as="pre"
        textStyle="codeSmall"
        color="fg.default"
        whiteSpace="pre-wrap"
        wordBreak="break-word"
        m="0"
      >
        {text}
      </Box>
    </Box>
  )
}

function StepRow({ step, chrome, open, onToggle }: {
  step: TraceStep
  chrome: TraceChrome
  // Panels open independently and stay open until the user closes them
  // — the parent owns the open set.
  open: boolean
  onToggle: () => void
}) {
  const detailId = useId()
  const failed = step.state === 'failed'
  // Every outcome says itself in WORDS in the row. Colour and glyph are the second
  // signal, never the only one — 'skipped' in particular takes the muted treatment
  // 'stopped' already has, because neither one is a failure.
  // `stateSuffix` REPLACES those words where the caller owns them (the sources account's
  // '— refused: …'); absent, every row reads exactly as it always has.
  const base = failed
    ? `${step.label} ${step.stateSuffix ?? '— didn’t finish'}`
    : step.state === 'stopped'
      ? `${step.label} ${step.stateSuffix ?? '— stopped'}`   // muted, never danger — stopping isn't failure
      : step.state === 'skipped'
        ? `${step.label} ${step.stateSuffix ?? '— skipped'}`
        : (step.resolvedLabel ?? step.label)
  const label = step.durationSuffix ? `${base} ${step.durationSuffix}` : base
  // A chevron needs REAL detail: the detail frame itself is the evidence.
  const expandable = !!step.detail

  const labelText = (
    <Text
      as="span"
      textStyle="codeSmall"
      whiteSpace="nowrap"
      overflow="hidden"
      textOverflow="ellipsis"
      title={label}
      minW={0}
    >
      {label}
    </Text>
  )

  if (!expandable) {
    // Inert row (no detail frame arrived): a
    // plain line, no hover affordance, no chevron — never an imitation of
    // unavailable detail.
    return (
      <Flex align="center" gap="7px" minW={0} color="fg.muted">
        <StepBullet chrome={chrome} failed={failed} />
        {labelText}
      </Flex>
    )
  }

  return (
    <Box minW={0}>
      <Button
        variant="plain"
        onClick={onToggle}
        aria-expanded={open}
        // Only reference the panel while it is in the DOM.
        aria-controls={open ? detailId : undefined}
        display="flex"
        w="100%"
        justifyContent="flex-start"
        alignItems="center"
        gap="5px"
        h="auto"
        minH="auto"
        px="6px"
        py="2px"
        ml="-6px"
        borderRadius="6px"
        color="fg.muted"
        fontWeight="inherit"
        _hover={{ bg: 'bg.hover', color: 'fg.default' }}
      >
        <Box
          as="span"
          display="inline-flex"
          aria-hidden="true"
          flexShrink={0}
          transform={open ? 'rotate(90deg)' : 'none'}
          transition="transform 0.15s"
          css={NO_MOTION_TRANSITION}
        >
          <ChevronRight size={12} />
        </Box>
        {labelText}
      </Button>
      {open && step.detail && (
        <MountReveal>
          <StepDetailPanel id={detailId} text={step.detail} />
        </MountReveal>
      )}
    </Box>
  )
}

function NarrationBlock({ text, live }: { text: string; live: boolean }) {
  // Non-live rounds clamp to 3 lines. Truncation is MEASURED (scrollHeight vs
  // clientHeight after layout, never a char-count guess), so the more/less
  // toggle renders only where the clamp really cut something — and it can't
  // flicker: the measure runs pre-paint, only while clamped.
  const [expanded, setExpanded] = useState(false)
  const [truncated, setTruncated] = useState(false)
  const textRef = useRef<HTMLParagraphElement>(null)
  const clamped = !live && !expanded
  useLayoutEffect(() => {
    const el = textRef.current
    if (!el || !clamped) return
    setTruncated(el.scrollHeight > el.clientHeight + 1)
  }, [text, clamped])
  return (
    <Box minW={0}>
      <Text
        ref={textRef}
        textStyle="bodySmall"
        color="fg.muted"
        lineHeight="1.55"
        whiteSpace="pre-wrap"
        wordBreak="break-word"
        lineClamp={clamped ? NARRATION_CLAMP_LINES : undefined}
      >
        {text}
      </Text>
      {!live && truncated && (
        // The toggle is the ONLY clickable — the text itself stays selectable.
        <Button
          variant="plain"
          onClick={() => setExpanded(v => !v)}
          aria-expanded={expanded}
          display="inline-flex"
          h="auto"
          minH="auto"
          px="4px"
          py="1px"
          ml="-4px"
          borderRadius="4px"
          color="fg.muted"
          _hover={{ bg: 'bg.hover', color: 'fg.default' }}
        >
          <Text as="span" textStyle="caption">{expanded ? 'less' : 'more'}</Text>
        </Button>
      )}
    </Box>
  )
}

function CapNoticeRow({ text }: { text: string }) {
  return (
    <Flex align="center" gap="7px" minW={0}>
      <Box as="span" display="inline-flex" color="warning.solid" flexShrink={0} aria-hidden="true">
        <TriangleAlert size={12} />
      </Box>
      <Text textStyle="codeSmall" color="fg.muted" minW={0}>{text}</Text>
    </Flex>
  )
}

// One narration-delimited round: the narration that opened it (absent for the
// leading group) plus the step/cap events that followed it.
interface RoundGroup {
  narration: string | null
  events: TraceEvent[]
}

function groupRounds(events: TraceEvent[]): RoundGroup[] {
  const groups: RoundGroup[] = []
  for (const e of events) {
    if (e.t === 'narration') {
      groups.push({ narration: e.text, events: [] })
      continue
    }
    if (groups.length === 0) groups.push({ narration: null, events: [] })
    groups[groups.length - 1].events.push(e)
  }
  return groups
}

function RoundPinchRow({ group, onExpand }: { group: RoundGroup; onExpand: () => void }) {
  const n = traceStepCount(group.events)
  let label = `${n} step${n === 1 ? '' : 's'}`
  if (group.narration) {
    const trimmed = group.narration.replace(/\s+/g, ' ').trim()
    const cut = trimmed.length > PINCH_NARRATION_CHARS ? `${trimmed.slice(0, PINCH_NARRATION_CHARS)}…` : trimmed
    label += ` — “${cut}”`
  }
  return (
    <Button
      variant="plain"
      onClick={onExpand}
      aria-expanded={false}
      display="flex"
      w="100%"
      justifyContent="flex-start"
      alignItems="center"
      gap="5px"
      h="auto"
      minH="auto"
      px="6px"
      py="2px"
      ml="-6px"
      borderRadius="6px"
      color="fg.muted"
      _hover={{ bg: 'bg.hover', color: 'fg.default' }}
    >
      <Box as="span" display="inline-flex" aria-hidden="true" flexShrink={0}>
        <ChevronRight size={12} />
      </Box>
      <Text as="span" textStyle="codeSmall" whiteSpace="nowrap" overflow="hidden" textOverflow="ellipsis" minW={0} title={label}>
        {label}
      </Text>
    </Button>
  )
}

// Crossed a module boundary — exported through this block, not by an `export` keyword
// on the declaration, so each body stays byte-identical for refactor_guard_ts.
export { PINCH_STEP_THRESHOLD, PINCH_ROUND_THRESHOLD, traceChrome, StepRow, StepDetailPanel,
  NarrationBlock, CapNoticeRow, groupRounds, RoundPinchRow }
export type { TraceChrome, RoundGroup }
