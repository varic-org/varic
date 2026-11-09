import React, { useState, useEffect } from 'react'
import { Box } from '@varic/ui'

// ─── The trace's disclosure primitive ─────────────────────────────────────────
// The 1fr↔0fr grid collapse every disclosure in the trace animates through, and the
// one motion rule it obeys. Split out of TurnTrace.tsx as the family's leaf: it
// imports nothing from its own siblings, so TraceRows and TurnTrace can both reach it
// without a cycle.

const NO_MOTION_TRANSITION = { '@media (prefers-reduced-motion: reduce)': { transition: 'none' } }

// The one trace motion rule — USER-INITIATED disclosures only (header toggle,
// panel open). Nothing auto-animates.
const REVEAL_TRANSITION = 'grid-template-rows 180ms ease-out'

function prefersReducedMotion(): boolean {
  return typeof window !== 'undefined'
    && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
}

// Grid-rows collapse (1fr↔0fr): animates to/from intrinsic height with no
// measured max-height and no layout jump. The content stays MOUNTED when
// closed, so `visibility` (delayed until the collapse ends) keeps it out of
// the a11y tree and tab order — and the list id stays in the DOM for
// aria-controls.
function Reveal({ open, children }: { open: boolean; children: React.ReactNode }) {
  return (
    <Box
      display="grid"
      gridTemplateRows={open ? '1fr' : '0fr'}
      transition={REVEAL_TRANSITION}
      css={NO_MOTION_TRANSITION}
    >
      <Box
        overflow="hidden"
        minH="0"
        visibility={open ? 'visible' : 'hidden'}
        transition={open ? 'visibility 0s' : 'visibility 0s linear 180ms'}
        css={NO_MOTION_TRANSITION}
      >
        {children}
      </Box>
    </Box>
  )
}

// Mount-time reveal for a detail panel: mounts at 0fr, opens on the next frame
// under the same 180ms rule (user-initiated — the panel only mounts on a row
// click). At 1fr the grid row is content-sized, so unbounded detail is never
// clipped once open.
function MountReveal({ children }: { children: React.ReactNode }) {
  const [open, setOpen] = useState(false)
  useEffect(() => {
    if (prefersReducedMotion()) { setOpen(true); return }
    let r2 = 0
    const r1 = requestAnimationFrame(() => { r2 = requestAnimationFrame(() => setOpen(true)) })
    return () => { cancelAnimationFrame(r1); cancelAnimationFrame(r2) }
  }, [])
  return (
    <Box
      display="grid"
      gridTemplateRows={open ? '1fr' : '0fr'}
      transition={REVEAL_TRANSITION}
      css={NO_MOTION_TRANSITION}
    >
      <Box overflow="hidden" minH="0">{children}</Box>
    </Box>
  )
}

// These crossed a module boundary when TurnTrace.tsx was split. They are exported here
// rather than by adding an `export` keyword to each declaration, which would make a
// moved body indistinguishable from an edited one to refactor_guard_ts.
export { NO_MOTION_TRANSITION, REVEAL_TRANSITION, prefersReducedMotion, Reveal, MountReveal }
