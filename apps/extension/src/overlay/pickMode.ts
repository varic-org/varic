import {
  DIRTY_TOAST,
  anchorAnnouncement,
  clickIntent,
  clickOnNothing,
  escTarget,
  hintFor,
  hoverKind,
  isShiftClick,
  lensAllowed,
} from './pickRules'
import { HELD_NONE } from './heldKeys'
import { OVERLAP_TOAST } from '../capture/measureMarks'
import { boxOf, needsScopeQuestion, resolveCandidate } from '../capture/elementWalk'
import { captureTarget } from '../capture/targetCapture'
import { classifyDegradation } from '../capture/degradation'
import { clear, el } from './dom'
import { contextRect, createPickCrop, ringRect } from '../capture/pickCrop'
import { createHighlightLayer } from './highlightLayer'
import { createHint } from './hintPill'
import { createLens } from './loupe'
import { createPickMeasure } from './pickMeasure'
import { createPreview } from './livePreview'
import { isJitter, normalizeDrag } from '../capture/measureGeometry'
import { openPickPopover } from './pickPopover'
import { placeBox, trackElements } from './overlayGeometry'
import { scanDuplicates } from '../capture/duplicateScan'
import { selectorOf } from './selectorLabel'
import type { CaptureResult } from '../capture/targetCapture'
import type { Held } from './heldKeys'
import type { ModeContext, ModeHandlers } from './modeContext'
import type { PickPopoverHandle } from './pickPopover'
import type { PickState } from './pickRules'
import type { Point } from '../capture/measureGeometry'
import type { Preview } from './livePreview'
import type { SiblingGroup } from '../capture/elementWalk'
import type { TrackHandle } from './overlayGeometry'

/**
 * Pick: the one picker mode. A plain click picks one element and opens the style popover; a
 * Shift-click sets or completes a measurement between two (Measure was its own mode until
 * 2026-10-13). SHIFT DECIDES, in every state — the table is `pickRules.ts`, pinned in Node;
 * this file does what it says. The measuring half is `pickMeasure.ts`.
 *
 * ONE PRESS, ONE BRANCH: the mode acts on `click` only, and branches on Shift. `pointerdown`
 * exists to remember where the press began and whether Shift was down for it: a Shift-DRAG is
 * not a Shift-click, and a Shift let go a moment before the mouse button still is one.
 */

export const GONE_TOAST = 'That element is gone — the page re-rendered. Pick it again.'

interface Picked {
  element: Element
  selection: HTMLElement
  preview: Preview
  tracking: TrackHandle
  popover: PickPopoverHandle
}

export function createPickMode(ctx: ModeContext): ModeHandlers {
  const highlight = createHighlightLayer(ctx.host.layers.highlight)
  const hint = createHint(ctx.host.layers.chrome)
  const popoverLayer = ctx.host.layers.popover
  // The pick-time crop (§6.2). Generation-guarded in `pickCrop.ts`: a re-pick or a teardown
  // supersedes a crop still in flight, and a submit before it lands ships without one.
  const crop = createPickCrop()
  const lens = createLens({
    layer: ctx.host.layers.loupe,
    still: (wanted) => ctx.pixels.still(wanted),
    viewport: ctx.viewport,
    dpr: () => window.devicePixelRatio,
  })
  const measure = createPickMeasure(ctx, {
    onClosed: () => finish(),
    onLost: () => {
      toIdle()
      ctx.toast(GONE_TOAST)
    },
  })

  let state: PickState = 'idle'
  let held: Held = HELD_NONE
  let picked: Picked | null = null
  /** The first element of a measurement, and once measured, the second. */
  let anchor: Element | null = null
  let second: Element | null = null
  let hovered: Element | null = null
  let literal = false
  let at: Point | null = null
  let pressFrom: Point | null = null
  let pressShift = false
  /** The refusal toast on screen, if any: it describes a state, and goes when the state does. */
  let refusal: string | null = null

  const syncHint = (): void => {
    const text = hintFor(state)
    if (text === null) hint.hide()
    else hint.show(text)
  }

  /** Drop everything chosen. Stays armed. A closed pick always gives the page its styles back. */
  function toIdle(): void {
    if (refusal !== null) ctx.dismissToast(refusal)
    refusal = null
    lens.hide()
    if (picked !== null) {
      picked.preview.revert()
      picked.tracking.stop()
      picked.popover.close()
      picked = null
    }
    crop.reset()
    measure.reset()
    clear(popoverLayer)
    clear(ctx.host.layers.select)
    highlight.hide()
    anchor = second = hovered = null
    state = 'idle'
    syncHint()
  }

  syncHint()

  /** A popover closed by its own Cancel, Esc or Add change: focus goes back to the dock. */
  function finish(): void {
    toIdle()
    ctx.finish()
  }

  const refuse = (message: string): void => {
    refusal = message
    ctx.toast(message)
  }

  const announceHover = (element: Element, group: SiblingGroup): void => {
    const box = boxOf(element)
    const text = (element.textContent ?? '').trim().slice(0, 40)
    const repeat = group.count >= 2 ? `, ${group.count} identical` : ''
    ctx.host.announce(
      `${element.tagName.toLowerCase()}, ${text}, ${Math.round(box.width)} by ${Math.round(box.height)} pixels${repeat}`,
    )
  }

  /** What the pointer is over, drawn for the state we are in. Redraws only on a change. */
  const hover = (force = false): void => {
    if (at === null) return
    const found = ctx.under(at.x, at.y)
    if (found === null) return
    const candidate = resolveCandidate(found, { literal, stopAt: null })
    if (!force && candidate === hovered) return
    hovered = candidate
    const from = picked?.element ?? anchor
    const kind = hoverKind(state, held.shift)
    if (kind === 'none') return
    if (kind === 'measure' && from !== null) {
      // Measuring: the live gap from the first element to this one, and no hover chrome.
      highlight.hide()
      measure.preview(from, candidate === from ? null : candidate, picked === null)
      return
    }
    if (anchor !== null) measure.preview(anchor, null, true)
    // The sibling pre-signal outlines every same-shape sibling here, so the designer learns
    // the answer to the scope question BEFORE being asked it.
    announceHover(candidate, highlight.show(candidate, { literal }))
  }

  const select = (element: Element): void => {
    const selection = el('div', 'box box--select')
    ctx.host.layers.select.append(selection)
    const box = boxOf(element)
    placeBox(selection, box)

    let captured: CaptureResult
    try {
      captured = captureTarget(element)
    } catch (err) {
      // A capture that threw is a pick that produced nothing. Say so and stay armed rather
      // than opening a popover over an empty target.
      ctx.toast(`Could not read that element (${String(err)}). Try the one around it.`)
      toIdle()
      return
    }

    // BOTH evidence captures happen NOW, at pick time, before the live preview can touch
    // the page. The duplicate scan (§6.3) is synchronous and must read the element's text
    // as picked — at submit time a previewed text change has already rewritten it, and a
    // scan then would hunt duplicates of the NEW string. The crop (§6.2) is async: the
    // overlay is curtained for the shot by `pixelService`, and the ring around the element
    // is composited in the encoder, never photographed off our chrome.
    const duplicates = scanDuplicates(element, { exclude: ctx.host.element })
    crop.start((wanted) =>
      ctx.pixels.crop(
        contextRect(box, ctx.viewport()),
        ctx.viewport(),
        ctx.env().dpr,
        { ring: ringRect(box) },
        wanted,
      ),
    )

    const preview = createPreview(element as HTMLElement)
    const popover = openPickPopover({
      layer: popoverLayer,
      element,
      captured,
      degradation: classifyDegradation({
        element,
        matched: captured.matched,
        ownText: captured.capture.text.own,
      }),
      preview,
      askScope: needsScopeQuestion(captured.capture.siblings),
      onEmphasise: (mode) => highlight.emphasise(mode),
      onCancel: finish,
      onToast: ctx.toast,
      announce: ctx.host.announce,
      onRegion: () => ctx.switchTo('region'),
      onSubmit(submission) {
        // `crop.taken()` is read BEFORE `finish()` resets it. Undefined when the designer
        // beat the encoder — the mark ships without the picture rather than waiting on it.
        ctx.submit({
          mode: 'pick',
          pick: { ...submission, image: crop.taken(), duplicates },
        })
        finish()
      },
    })
    const tracking = trackElements([element], {
      onFrame: ([moved]) => placeBox(selection, moved),
      onLost() {
        toIdle()
        ctx.toast(GONE_TOAST)
      },
    })
    picked = { element, selection, preview, tracking, popover }
    state = 'picked'
    syncHint()
  }

  /** The second element is named. Refused, with the first one kept, when the two overlap. */
  const measureTo = (from: Element, to: Element): void => {
    const mark = measure.markFor(from, to)
    if (mark === null) {
      refuse(OVERLAP_TOAST)
      return
    }
    // From a pick, the pick is simply abandoned — scope question and all: a measurement has
    // no scope, and `clickIntent` has already refused if there were unsaved steps to lose.
    toIdle()
    anchor = from
    second = to
    state = 'measured'
    syncHint()
    measure.open(mark, from, to)
  }

  return {
    onPointerDown(event) {
      pressFrom = { x: event.clientX, y: event.clientY }
      pressShift = event.shiftKey
    },
    onPointerMove(event) {
      at = { x: event.clientX, y: event.clientY }
      literal = event.altKey
      if (hoverKind(state, held.shift) === 'none') return
      hover()
      if (lens.shown()) lens.moveTo(at, hovered === null ? null : boxOf(hovered))
    },
    onClick(event) {
      lens.hide()
      const point = { x: event.clientX, y: event.clientY }
      const from = pressFrom
      pressFrom = null
      const shift = isShiftClick(pressShift, event.shiftKey)
      pressShift = false
      // A press that travelled is a drag, and a Shift-drag is nothing at all.
      if (shift && from !== null && !isJitter(normalizeDrag(from, point))) return
      const found = ctx.under(point.x, point.y)
      if (found === null) {
        // A plain click on nothing still lets go of whatever was open, as it always did.
        if (clickOnNothing(state, shift) === 'idle') toIdle()
        return
      }
      const element = resolveCandidate(found, { literal: event.altKey, stopAt: null })
      const first = picked?.element ?? anchor
      const intent = clickIntent(state, {
        shift,
        sameElement: element === first || element === second,
        dirty: picked?.popover.isChanged() ?? false,
      })
      if (intent === 'ignore') return
      if (intent === 'refuse-dirty') {
        refuse(DIRTY_TOAST)
        return
      }
      if (intent === 'measure') {
        measureTo(first as Element, element)
        return
      }
      // A plain click re-picks whatever is under the cursor: a mis-pick costs one click.
      toIdle()
      if (intent === 'pick') {
        select(element)
        return
      }
      anchor = element
      state = 'anchored'
      measure.anchor(element)
      syncHint()
      ctx.host.announce(anchorAnnouncement(selectorOf(element)))
    },
    onHeld(next) {
      const was = held
      held = next
      if (was.shift !== next.shift) {
        // Shift switches the measuring preview on and off. Anchored, its off is the plain
        // hover; picked, its off is nothing — the popover is the thing to read again.
        if (state === 'anchored') hover(true)
        // (Not drawn on the keydown itself: Shift is also the stepper's fine-step key, and the
        // pointer may be on the popover. The preview starts with the next move over the page.)
        if (picked !== null) {
          hovered = null
          if (!next.shift) measure.reset()
        }
      }
      if (was.lens === next.lens) return
      if (next.lens && at !== null && lensAllowed(state)) {
        lens.request(at, hovered === null ? null : boxOf(hovered))
      } else {
        lens.hide()
      }
    },
    onKey(event) {
      if (event.key === 'Alt') {
        literal = event.type === 'keydown'
        return false
      }
      if (event.type !== 'keydown' || event.key !== 'Escape') return false
      // One rung per press: whatever is chosen goes; with nothing chosen, the controller disarms.
      const rung = escTarget(state)
      if (rung === 'disarm') return false
      if (rung === 'drop') toIdle()
      else finish()
      return true
    },
    exit() {
      toIdle()
      hint.hide()
    },
  }
}
