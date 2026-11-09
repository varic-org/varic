import { boxFromRect, formatSize, rectFromBox, snappedGap } from '../capture/measureGeometry'
import { boxOf } from '../capture/elementWalk'
import { buildMeasureStepper } from './measureStepper'
import { candidateAnnouncement } from './pickRules'
import { captureTarget } from '../capture/targetCapture'
import { createMeasureLayer } from './measureLayer'
import { gapMark, steppableValue } from '../capture/measureMarks'
import { marksAreMeasured } from '../capture/markIntent'
import { openAreaPopover } from './popoverArea'
import { selectorOf } from './selectorLabel'
import { isGone, placeClearOf, trackElements, unionBox } from './overlayGeometry'
import type { AreaPopoverHandle, Fact } from './popoverArea'
import type { MeasureMark } from '../capture/measureMarks'
import type { ModeContext } from './modeContext'
import type { TargetCapture } from '../types/target'
import type { TrackHandle } from './overlayGeometry'

/**
 * The measuring half of Pick: the drawing between two elements, and the distance popover.
 * Measure was a mode of its own until 2026-10-13; it is a Shift-click now, and this is what
 * that mode's body became. `pickMode.ts` decides WHEN (pickRules.ts); this draws and commits.
 *
 * EVERY MARK COMMITTED HERE IS ANCHORED TO TWO ELEMENTS, and goes out exactly as it always
 * did: `ctx.submit({ mode: 'measure', … })`, two targets, the same intent shape.
 */

export interface PickMeasureHooks {
  /** The distance popover closed, by Cancel, Esc or Add change. */
  onClosed(): void
  /** An element being measured left the page. */
  onLost(): void
}

export interface PickMeasure {
  /** The first element is chosen: draw it, and follow it. */
  anchor(element: Element): void
  /**
   * The live measurement from `from` to the hovered element. `drawFrom` is false from a
   * PICKED element, whose selection box already marks it.
   */
  preview(from: Element, candidate: Element | null, drawFrom: boolean): void
  /** The mark between two elements, or null when they overlap and there is no gap to name. */
  markFor(from: Element, to: Element): MeasureMark | null
  /** Both elements named: keep the drawing on them and open the distance popover. */
  open(mark: MeasureMark, from: Element, to: Element): void
  reset(): void
}

export function createPickMeasure(ctx: ModeContext, hooks: PickMeasureHooks): PickMeasure {
  const draw = createMeasureLayer(ctx.host.layers.measure)
  let view: { from: Element; candidate: Element | null; drawFrom: boolean; named: boolean } | null = null
  let tracking: TrackHandle | null = null
  let popover: AreaPopoverHandle | null = null

  const render = (): void => {
    if (view === null) return
    const from = boxOf(view.from)
    const candidate = view.candidate === null ? null : boxOf(view.candidate)
    draw.render({
      anchor: view.drawFrom ? from : null,
      candidate,
      named: view.named,
      gap: candidate === null ? null : snappedGap(from, candidate),
    })
  }

  const track = (elements: Element[]): void => {
    tracking?.stop()
    tracking = trackElements(elements, { onFrame: render, onLost })
  }

  /**
   * Something being followed left the page. A hovered CANDIDATE that vanished takes only the
   * live preview with it — its box and gap badge used to stay on screen, pointing at nothing,
   * until the pointer next moved. Anything else gone ends the measurement.
   */
  function onLost(): void {
    if (view === null || view.named || isGone(view.from, boxOf(view.from)) || view.candidate === null) {
      hooks.onLost()
      return
    }
    view = { ...view, candidate: null }
    track([view.from])
    render()
  }

  const captureOf = (elements: Element[]): { targets: TargetCapture[]; failed: number } => {
    const targets: TargetCapture[] = []
    let failed = 0
    for (const element of elements) {
      try {
        targets.push(captureTarget(element).capture)
      } catch {
        // An element we could not read is a fact about the capture, not a reason to lose the
        // measurement — the geometry is still true and the count says one is missing.
        failed++
      }
    }
    return { targets, failed }
  }

  const reset = (): void => {
    popover?.close()
    popover = null
    tracking?.stop()
    tracking = null
    view = null
    draw.reset()
  }

  return {
    anchor(element) {
      reset()
      view = { from: element, candidate: null, drawFrom: true, named: false }
      track([element])
      render()
    },
    preview(from, candidate, drawFrom) {
      view = { from, candidate, drawFrom, named: false }
      track(candidate === null ? [from] : [from, candidate])
      render()
      if (candidate === null) return
      const box = boxOf(candidate)
      ctx.host.announce(
        candidateAnnouncement(
          selectorOf(candidate),
          { w: box.width, h: box.height },
          snappedGap(boxOf(from), box),
          selectorOf(from),
        ),
      )
    },
    markFor(from, to) {
      return gapMark(boxOf(from), boxOf(to), { a: selectorOf(from), b: selectorOf(to) }).mark
    },
    open(mark, from, to) {
      reset()
      view = { from, candidate: to, drawFrom: true, named: true }
      track([from, to])
      render()
      ctx.host.announce(
        mark.kind === 'inset'
          ? `insets ${mark.label}`
          : `gap ${mark.label} between ${selectorOf(from)} and ${selectorOf(to)}`,
      )
      const { targets, failed } = captureOf([from, to])
      const steppable = steppableValue(mark)
      const facts: Fact[] = [
        { text: mark.label, kind: 'measured' },
        ...[from, to].map((element): Fact => ({
          text: `${formatSize(rectFromBox(boxOf(element)))} px`,
          kind: 'measured',
        })),
      ]
      const stepper = steppable === null ? undefined : buildMeasureStepper(steppable)
      popover = openAreaPopover({
        layer: ctx.host.layers.popover,
        kind: mark.kind === 'inset' ? 'PADDING' : 'DISTANCE',
        subject: mark.kind === 'gap' ? `${mark.from} → ${mark.to}` : mark.kind === 'inset' ? mark.outer : mark.selector,
        anchor: boxFromRect(mark.rect),
        // Clear of BOTH elements and the drawing between them when any side has room: opening
        // on top of the two things just measured hides the measurement being asked about.
        place: (node) => placeClearOf(node, unionBox(boxOf(from), boxOf(to)), boxFromRect(mark.rect)),
        factsLabel: 'MEASURED ON THE PAGE',
        facts,
        extra: stepper,
        hasMeasurement: marksAreMeasured([mark]),
        textLabel: 'NOTE (OPTIONAL)',
        placeholder: 'Anything else about it?',
        announce: ctx.host.announce,
        onCancel: () => hooks.onClosed(),
        onSubmit({ disposition, note }) {
          ctx.submit({
            mode: 'measure',
            measure: {
              marks: [mark],
              targets,
              disposition,
              change: stepper?.read() ?? undefined,
              note,
              env: ctx.env(),
              caps: { targets_failed_count: failed },
            },
          })
          hooks.onClosed()
        },
      })
    },
    reset,
  }
}
