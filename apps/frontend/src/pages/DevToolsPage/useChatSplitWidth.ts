import { useCallback, useEffect, useRef, useState } from 'react'

// FB-21: the chat|right-pane split width. A hook, not a context — one consumer.
//
// Written for the chat|preview divider; the PLAN pane inherited it when preview was removed,
// because the rail was always the rail and preview was only its first occupant.
//
// SPLIT_DEFAULT must stay exactly 420 — it is the blessed rail width (2026-07-12) and a fresh
// browser has empty storage, so "no stored width" has to land on the blessed number, not near it.
// NOTHING MACHINE-CHECKS THIS. Treat the constant as human-owned; see R109's gap_accepted.
export const SPLIT_DEFAULT = 420
// 380, not the 360 the old minW inherited: 360 was never reachable (the rail was a fixed
// 420 inside a clamp that never bound), so it is an untested number, not a working floor.
export const SPLIT_MIN = 380
export const KEY_STEP = 24
const HANDLE_W = 9
// The floor the right pane may never be squeezed below. Named PREVIEW_MIN until the
// preview feature was removed; the number is the pane's, not that feature's.
const PANE_MIN = 480

const LS_KEY = 'varic.chatSplit'

// The pane's 480px floor is the ONLY ceiling — no fixed maximum.
//
// INVARIANT (min <= max): 380 + 9 + 480 = 869, so any container wide enough to show a rail
// at all satisfies it. `containerW` must be the CONTENT width from contentRef's
// ResizeObserver and never window.innerWidth — the sidebar and panel chrome make the window
// wider than the content, and clamping against the window would permit a rail that squeezes
// the pane below its floor.
//
// The replaceMode carve-out that used to qualify this invariant went with preview: below
// 1200px the preview replaced the thread entirely and no handle rendered. The plan pane has
// no such mode, so the handle now renders wherever the rail does.
export function maxFor(containerW: number): number {
  return Math.max(SPLIT_MIN, containerW - PANE_MIN - HANDLE_W)
}

export function clampSplit(px: number, containerW: number): number {
  // containerW <= 0 is pre-layout (the ResizeObserver has not fired yet). No ceiling is
  // knowable, so apply the floor only — clamping against a 0-width container would pin a
  // fresh browser to SPLIT_MIN and break the blessed 420 default.
  if (containerW <= 0) return Math.max(px, SPLIT_MIN)
  return Math.min(Math.max(px, SPLIT_MIN), maxFor(containerW))
}

// Writes are made at REST only (see the hook) — never on the pointermove path.
function save(px: number) {
  try {
    window.localStorage.setItem(LS_KEY, JSON.stringify({ w: px }))
  } catch {
    // ignore quota / disabled storage
  }
}

// Restore failure — missing, malformed, or storage disabled — is SPLIT_DEFAULT, silently.
function restore(): number {
  if (typeof window === 'undefined') return SPLIT_DEFAULT
  try {
    const raw = window.localStorage.getItem(LS_KEY)
    if (!raw) return SPLIT_DEFAULT
    const p = JSON.parse(raw)
    return typeof p.w === 'number' && Number.isFinite(p.w) ? p.w : SPLIT_DEFAULT
  } catch {
    return SPLIT_DEFAULT
  }
}

// One GLOBAL key, deliberately not per-project: a rail that changes width when you switch
// projects is a bug that looks like a feature.
export function useChatSplitWidth(containerW: number) {
  const [width, setState] = useState(() => clampSplit(restore(), containerW))

  // The persisted value is written at REST, never per frame. A persist effect keyed on [width]
  // — which is what this was — fires on every pointermove, i.e. 60–120 SYNCHRONOUS setItem calls
  // per second on the drag path. `widthRef` is what commit() writes, and it is updated
  // synchronously at every point state changes rather than from an effect: the keyboard handler
  // calls setWidth(px) and commit() in the SAME tick, and an effect-synced ref would still hold
  // the previous value and persist the wrong width.
  const widthRef = useRef(width)

  // Clamp #3 (read at init, write in setWidth, and here on every container-resize tick):
  // shrinking the window must pull the rail in rather than crush the preview. Deliberately does
  // NOT persist — a window temporarily dragged narrow must not destroy the width the user chose,
  // and restore() runs through clampSplit anyway, so a too-large stored value is harmless.
  useEffect(() => {
    if (containerW <= 0) return
    setState(w => {
      const next = clampSplit(w, containerW)
      widthRef.current = next
      return next
    })
  }, [containerW])

  // Live: state only. The preview reflowing IS the feedback; storage is not involved.
  const setWidth = useCallback((px: number) => {
    const next = clampSplit(px, containerW)
    widthRef.current = next
    setState(next)
  }, [containerW])

  // End of a gesture — pointerup/cancel/lostpointercapture, or a keyboard step. Stable identity
  // (empty deps) so wiring it to the handle never re-creates the drag callbacks.
  const commit = useCallback(() => save(widthRef.current), [])

  // Double-click reset is a FINISHED gesture — no drag end is coming, so it persists itself.
  const reset = useCallback(() => {
    widthRef.current = SPLIT_DEFAULT
    setState(SPLIT_DEFAULT)
    save(SPLIT_DEFAULT)
  }, [])

  return { width, setWidth, commit, reset }
}
