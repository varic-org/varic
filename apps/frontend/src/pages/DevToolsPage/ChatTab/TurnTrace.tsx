import React, { useState, useRef, useId } from 'react'
import type { ReactNode } from 'react'
import { Box, Flex, Text, Button, VaricLoader } from '@varic/ui'
import { ChevronRight } from '@varic/ui/icons'
import type { TraceEvent, TraceStep, TurnTraceData } from './types'
import { traceStepCount } from './trace'
import { NO_MOTION_TRANSITION, Reveal } from './TraceReveal'
import { CapNoticeRow, groupRounds, NarrationBlock, PINCH_ROUND_THRESHOLD, PINCH_STEP_THRESHOLD,
  RoundPinchRow, StepRow, traceChrome } from './TraceRows'

// ─── Per-turn trace (chat trace redesign — replaces ActivityLog v1) ───────────
// "The turn is a timeline, the answer is the product." Each assistant turn is a
// chronological timeline: narration blocks + unified step rows woven in frame
// order, grouped by round, on a 2px border.subtle left rail (maxW 760px).
// App-level composition, deliberately NOT a design-system addition (@varic/ui
// has no disclosure primitive; this is single-use chat-domain layout — the v1
// precedent).
//
// Tuned over three rounds of live use — these override the original spec's
// choreography:
//   • NOTHING auto-animates and NOTHING auto-collapses. The done frame changes
//     the trace's state NOT AT ALL: expanded stays expanded, open panels stay
//     open; collapse is purely MANUAL via the header toggle. The 180ms motion
//     rule applies ONLY to user-initiated disclosures (header toggle, panel
//     open). The done moment must move NOTHING the user is reading — the
//     header is mounted from STREAMING START (so it never pushes content down
//     at done), and the answer bubble simply appears below the last block.
//   • Liveness is the HEADER LOADER (the "two beats" brand mark, @varic/ui's
//     VaricLoader): the accordion-icon slot — a FIXED 24×12 box in
//     every state — holds the self-writing mini Varic mark for the whole
//     streaming phase (the one live signal per turn) and becomes the chevron
//     in the same box at the terminal frame. No liveness row, no per-step dot,
//     no narration caret; the 'Thinking…' liveness status is not rendered as a
//     row (the resolved 'Thought for Ns' step still is).
//   • Detail panels open INDEPENDENTLY and stay open until closed (no
//     single-open accordion). State is lifted here so panels survive the
//     streaming→done remount of the woven subtree.
//   • NO nested vertical scroller anywhere — no panel-body cap, no outer
//     backstop; natural page scroll owns everything.
//   • Mass budget: non-live narration clamps to 3 lines (more/less only where
//     truly truncated); rounds pinch from the moment a 3rd round exists (the
//     pinch decision LATCHES for the life of the instance, so the final
//     round's promotion at done can never un-pinch rows above); no Copy button.
//
// phase:
//   streaming — woven flow under the loader header (label empty pre-first-
//               step, then '▾ N steps'); the TRANSCRIPT owns the live edge
//               (v1's inner scroller is cut)
//   done      — the loader becomes the chevron in the same slot; label gains
//               '· Ns'; state untouched (see above)
//   error     — frozen expanded above the danger card; the unresolved row gets
//               a danger × + '— didn’t finish'; header suffix '— failed'

// The rows this timeline is built from are in TraceRows.tsx; the disclosure primitive
// and the motion rule are in TraceReveal.tsx. THE STATE STAYS HERE, on purpose: the
// per-panel open set is lifted to this component so panels survive the streaming→done
// remount of the woven subtree, and the done frame changes none of it.

function formatDuration(ms: number): string {
  const s = Math.max(1, Math.round(ms / 1000))
  if (s < 60) return `${s}s`
  return `${Math.floor(s / 60)}m ${s % 60}s`
}

export function TurnTrace({
  events, phase, runtime, durationMs, failed = false, stopped = false, headerLabel, headerAction,
  liveFooter,
}: {
  events: TraceEvent[]
  phase: 'streaming' | 'done' | 'error'
  // The dialect the turn runs/ran on ('claude' | 'codex' | 'pi' | 'endpoint');
  // absent = unknown → claim-nothing chrome (see traceChrome).
  runtime?: string
  durationMs?: number
  failed?: boolean
  /** The person pressed Stop: header suffix '— stopped', muted — stopping isn't failure. */
  stopped?: boolean
  // ─── Three ADDITIVE slots, added for the setup run trace ────────────────────
  // Every one of them is absent on every existing call site, so the chat turn
  // renders byte-identically to before.
  /** Replaces the derived 'N steps · Ns' label — the setup run says 'step 3 of 7 · 41s'. */
  headerLabel?: string
  /** Sits to the RIGHT of the header label, outside its toggle button (the setup Stop). */
  headerAction?: ReactNode
  /** Inside the rail, after the last row — the live ActivityAge line. */
  liveFooter?: ReactNode
}) {
  // Expanded by default for a LIVE instance (streaming shows the woven flow);
  // a post-hoc mount (scrollback re-entering the view) starts collapsed. The
  // done frame NEVER touches this — collapse is manual only.
  const [expanded, setExpanded] = useState(phase !== 'done')
  const [expandedPinches, setExpandedPinches] = useState<ReadonlySet<number>>(new Set())
  // Detail panels open INDEPENDENTLY and stay open until the user closes them.
  // State lives here so open panels survive the streaming→done remount of the
  // woven subtree. Row identity = the group:event position the rows key by.
  const [openStepKeys, setOpenStepKeys] = useState<ReadonlySet<string>>(new Set())
  const listId = useId()

  // Phase transitions, adjusted DURING render: only the ERROR freeze remains —
  // the done frame deliberately changes nothing (no collapse, no animation).
  const [prevPhase, setPrevPhase] = useState(phase)
  if (phase !== prevPhase) {
    setPrevPhase(phase)
    if (phase === 'error') setExpanded(true)
  }

  const streaming = phase === 'streaming'
  const chrome = traceChrome(runtime)
  const stepCount = traceStepCount(events)
  // Zero-step turns render NOTHING post-hoc (never '0 steps'); streaming keeps
  // the bare liveness dot until the first frame lands.
  if (!streaming && stepCount === 0 && !headerLabel) return null

  const groups = groupRounds(events)
  // A caller-named header is itself a reason to render: the setup run's 'step 3 of 7'
  // is meaningful before its first row lands, and a zero-step turn with a label is not
  // the '0 steps' case the guard above exists to suppress.
  // Pinch completed rounds from the moment a 3rd round exists, or past the
  // step ceiling — and LATCH the decision: at done the final round's promotion
  // removes its group, and an un-latched threshold would un-pinch the rounds
  // above at exactly the moment nothing may move (the no-jitter rule). The
  // current round always renders full.
  const pinchLatchRef = useRef(false)
  if (groups.length > PINCH_ROUND_THRESHOLD || stepCount > PINCH_STEP_THRESHOLD) {
    pinchLatchRef.current = true
  }
  const pinching = pinchLatchRef.current

  const woven = (
    <Box
      id={listId}
      role={streaming ? 'log' : undefined}
      aria-live={streaming ? 'polite' : undefined}
      borderLeft="2px solid"
      borderColor="border.subtle"
      pl="10px"
      display="flex"
      flexDirection="column"
      gap="4px"
    >
      {groups.map((group, gi) => {
        const isLastGroup = gi === groups.length - 1
        const pinched = pinching && !isLastGroup && traceStepCount(group.events) > 0
          && !expandedPinches.has(gi)
        if (pinched) {
          return (
            <RoundPinchRow
              key={gi}
              group={group}
              onExpand={() => setExpandedPinches(prev => new Set(prev).add(gi))}
            />
          )
        }
        return (
          <React.Fragment key={gi}>
            {group.narration !== null && (
              <NarrationBlock text={group.narration} live={streaming && isLastGroup} />
            )}
            {group.events.map((e, ei) => {
              if (e.t === 'cap') return <CapNoticeRow key={ei} text={e.text} />
              const rowKey = `${gi}:${ei}`
              return (
                <StepRow
                  key={ei}
                  step={e as TraceStep}
                  chrome={chrome}
                  open={openStepKeys.has(rowKey)}
                  onToggle={() => setOpenStepKeys(prev => {
                    const next = new Set(prev)
                    if (next.has(rowKey)) next.delete(rowKey)
                    else next.add(rowKey)
                    return next
                  })}
                />
              )
            })}
          </React.Fragment>
        )
      })}
      {liveFooter}
    </Box>
  )

  // The header mounts at STREAMING START: pre-first-step it shows the loader
  // alone with an EMPTY label (never '0 steps' — a zero-width space keeps the
  // line box, so the button's height never changes when the count appears).
  // At done the label gains '· Ns' — horizontal growth only, the accepted done
  // change; the loader→chevron swap happens inside the fixed 24×12 slot, so
  // the terminal frame shifts nothing.
  const dur = !streaming && durationMs != null ? formatDuration(durationMs) : null
  const derivedLabel = stepCount > 0
    ? `${stepCount} step${stepCount === 1 ? '' : 's'}${dur ? ` · ${dur}` : ''}${streaming ? '' : failed ? ' — failed' : stopped ? ' — stopped' : ''}`
    : ''
  const label = headerLabel ?? derivedLabel
  return (
    <Box w="100%">
      {streaming && (
        // One 'Assistant is working' announcement per turn: role=status,
        // announced once on mount, silent after (content never changes), gone
        // at the terminal frame. Visually hidden via the standard clip pattern
        // (@varic/ui exports no VisuallyHidden). Deliberately OUTSIDE the
        // toggle button — a live region inside a button reads wrong.
        <Box
          as="span"
          role="status"
          position="absolute"
          w="1px"
          h="1px"
          m="-1px"
          p="0"
          overflow="hidden"
          border="0"
          css={{ clip: 'rect(0 0 0 0)', whiteSpace: 'nowrap' }}
        >
          Assistant is working
        </Box>
      )}
      <Button
        variant="plain"
        onClick={() => setExpanded(v => !v)}
        aria-expanded={expanded}
        // The woven list stays mounted (grid-collapsed, visibility-hidden),
        // so its id is always in the DOM — the reference is always valid.
        aria-controls={listId}
        aria-label={streaming && !headerLabel
          ? `working — ${expanded ? 'hide' : 'show'} the trace`
          : `${label} — ${expanded ? 'hide' : 'show'} the trace`}
        display="inline-flex"
        alignItems="center"
        gap="5px"
        h="auto"
        minH="auto"
        px="6px"
        py="3px"
        borderRadius="6px"
        color="fg.muted"
        _hover={{ bg: 'bg.hover', color: 'fg.default' }}
      >
        {/* THE SLOT LAW (no-jitter): a fixed 24×12 box in EVERY state and on
            every turn — the mini mark (≈21×12 at 16:9) centers here while
            streaming, and the chevron centers in the SAME box at done and on
            every post-hoc/collapsed header, so the label's x-position never
            shifts at the terminal frame or between historic turns. Keyed by
            phase so the swap REMOUNTS the slot: the chevron lands already
            rotated for the current expanded state (initial styles don't
            transition — nothing auto-animates at done); user toggles after
            still get the 0.15s turn. */}
        <Box
          key={streaming ? 'loader' : 'chevron'}
          as="span"
          display="inline-flex"
          alignItems="center"
          justifyContent="center"
          w="24px"
          h="12px"
          flexShrink={0}
          aria-hidden="true"
          transform={!streaming && expanded ? 'rotate(90deg)' : 'none'}
          transition="transform 0.15s"
          css={NO_MOTION_TRANSITION}
        >
          {/* 1.6s: brisker than the component default, tuned in live use.
              mono + accent.solid: in-app chrome follows the active palette
              (blue on Iris, green on Classic) — the brand gradient is for
              identity surfaces (boot screen), not themed chrome. */}
          {streaming
            ? <Box as="span" display="inline-flex" color="accent.solid">
                <VaricLoader height={12} durationS={1.6} variant="mono" />
              </Box>
            : <ChevronRight size={12} />}
        </Box>
        {/* Zero-width space keeps the line box when the label is empty
            (pre-first-step), so the button's height never jumps. */}
        <Text as="span" textStyle="caption">{label || '\u200B'}</Text>
      </Button>
      {/* OUTSIDE the toggle: a button inside a button is not a thing, and Stop must
          not also collapse the trace. */}
      {headerAction}
      <Reveal open={expanded}>
        {/* pb 2px: with the turn wrapper's mb 10px this makes the expanded
            trace→answer gap 12px while the collapsed header→answer gap stays
            10px (the Reveal clips this padding when closed) — the designer's
            spacing spec from static styles alone, constant across the
            streaming→done flip (zero-jitter contract). */}
        <Box mt="4px" pb="2px">{woven}</Box>
      </Reveal>
    </Box>
  )
}

// A finished turn's trace slot, ABOVE the bubble — nothing renders below it. A turn with
// steps gets the collapsible header; one stopped before its first step still says so here,
// so a stop is never silence.
/** The finished turn's trace slot. CALLED, never rendered as `<DoneTrace>`: a component of its
 *  own here would be a new element type where the live turn drew `<Flex><TurnTrace>`, so React
 *  would remount the trace at the done frame and reset what the person opened (R138: the done
 *  frame changes the trace state NOT AT ALL). */
export function doneTrace(events: TraceEvent[], trace?: TurnTraceData) {
  if (events.some(e => e.t === 'step')) {
    return (
      <Flex justify="flex-start" mb="10px">
        <TurnTrace events={events} phase="done" runtime={trace?.runtime}
          durationMs={trace?.durationMs} failed={trace?.failed} stopped={trace?.stopped} />
      </Flex>
    )
  }
  return trace?.stopped ? <Text textStyle="caption" color="fg.muted" mb="10px">Stopped</Text> : null
}
