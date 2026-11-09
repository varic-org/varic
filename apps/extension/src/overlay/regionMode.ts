import { NO_ELEMENTS_CAUTION, NO_ELEMENTS_VALUE, isDiscardableRegion } from '../capture/regionGeometry'
import { imageFact } from '../capture/imageFact'
import { block } from './popoverShell'
import { boxFromRect, formatSize, normalizeDrag } from '../capture/measureGeometry'
import { clear, el } from './dom'
import { createHint } from './hintPill'
import { defaultDisposition, regionIsMeasured } from '../capture/markIntent'
import { captureRankedTargets, describeElements, scanRegion } from '../capture/regionScan'
import { openAreaPopover } from './popoverArea'
import type { AreaPopoverHandle, Fact } from './popoverArea'
import type { ModeContext, ModeHandlers } from './modeContext'
import type { ImageEvidence } from '../capture/bitmapSource'
import type { Point } from '../capture/measureGeometry'
import type { Rect } from '../types/target'

/**
 * Region (§7.1, plan §5.3). Drag a box; it captures the rectangle AND every element the
 * rectangle crosses.
 *
 * IT NOW CARRIES A REAL CROP. The screenshot is taken BEFORE the selection rectangle is drawn
 * and with our overlay hidden, so the image is the page as the designer sees it rather than
 * the page with our pink box over the thing they were pointing at. The crop is taken first and
 * the popover opens second, so what the popover says about the image is what actually happened
 * — a chip that promises a picture and a packet that carries none is the failure this whole
 * evidence shape exists to prevent.
 */

export const HINT = "Drag a box around anything the picker can't reach"

export function createRegionMode(ctx: ModeContext): ModeHandlers {
  const hint = createHint(ctx.host.layers.chrome)
  const box = el('div', 'mbox mbox--region')
  let from: Point | null = null
  let popover: AreaPopoverHandle | null = null
  /**
   * Which drag the awaited crop belongs to. `open` waits on a screenshot, and across that wait
   * the designer can drag again, press Esc, switch mode or disarm — the popover must then
   * NOT open: bumped by every open, reset and exit, checked after the await.
   */
  let token = 0

  hint.show(HINT)

  const drawRect = (rect: Rect | null): void => {
    clear(ctx.host.layers.select)
    if (rect === null) return
    box.style.left = `${rect.x}px`
    box.style.top = `${rect.y}px`
    box.style.width = `${rect.w}px`
    box.style.height = `${rect.h}px`
    ctx.host.layers.select.append(box)
  }

  const reset = (): void => {
    token++
    popover?.close()
    popover = null
    from = null
    drawRect(null)
    hint.show(HINT)
    ctx.finish()
  }

  const elementsBlock = (labels: string[], dropped: number): HTMLElement => {
    const list = el('div', 'pop__list')
    if (labels.length === 0) {
      list.append(el('span', 'fact fact--absent', NO_ELEMENTS_VALUE))
      const caution = el('div', 'pop__warn', NO_ELEMENTS_CAUTION)
      const wrap = el('div')
      wrap.append(list, caution)
      return block('ALSO CAPTURED UNDER THE BOX', wrap)
    }
    list.textContent = labels.join(', ')
    if (dropped > 0) list.append(el('span', 'fact fact--absent', `+${dropped} more not captured`))
    return block('ALSO CAPTURED UNDER THE BOX', list)
  }

  const open = async (rect: Rect): Promise<void> => {
    // Shot first, box second: the crop must not contain the box that framed it.
    const mine = ++token
    const image: ImageEvidence = await ctx.pixels.crop(
      rect,
      ctx.viewport(),
      ctx.env().dpr,
      undefined,
      () => mine === token,
    )
    if (mine !== token) return
    drawRect(rect)
    const scan = scanRegion(rect, { exclude: ctx.host.element })
    // Lockstep capture: targets and elements_ranked share one order, best fit first, so
    // the objective can say which element the box WRAPS and which merely contains it.
    const { targets, elementsRanked, failed } = captureRankedTargets(scan.elements)
    const measured = regionIsMeasured(targets.length)
    const facts: Fact[] = [
      { text: `${formatSize(rect)} px`, kind: 'drawn' },
      imageFact(image),
    ]
    popover = openAreaPopover({
      layer: ctx.host.layers.popover,
      kind: 'REGION',
      subject: `${Math.round(rect.w)} × ${Math.round(rect.h)} px`,
      anchor: boxFromRect(rect),
      factsLabel: 'THIS REGION',
      facts,
      extraBlocks: [elementsBlock(describeElements(scan.elements.map((r) => r.element)), scan.dropped)],
      hasMeasurement: measured,
      textLabel: 'WHAT SHOULD CHANGE?',
      placeholder: 'Bars are too thin, and the labels sit too close',
      announce: ctx.host.announce,
      onCancel: () => reset(),
      onSubmit({ disposition, note }) {
        ctx.submit({
          mode: 'region',
          region: {
            rect,
            targets,
            image,
            elementsFound: scan.found,
            elementsRanked,
            disposition,
            note,
            env: ctx.env(),
            caps: {
              elements_truncated: scan.truncated,
              elements_dropped_count: scan.dropped,
              elements_failed_count: failed,
              scan_incomplete: scan.scanIncomplete,
              image_available: image.available,
            },
          },
        })
        reset()
      },
    })
    ctx.host.announce(
      `region ${Math.round(rect.w)} by ${Math.round(rect.h)} pixels, ${targets.length} elements, ` +
        `defaulting to ${defaultDisposition(measured)}`,
    )
  }

  return {
    onPointerDown(event) {
      if (popover !== null) return
      from = { x: event.clientX, y: event.clientY }
    },
    onPointerMove(event) {
      if (popover !== null || from === null) return
      drawRect(normalizeDrag(from, { x: event.clientX, y: event.clientY }))
    },
    onPointerUp(event) {
      if (popover !== null) return
      const start = from
      from = null
      if (start === null) return
      const rect = normalizeDrag(start, { x: event.clientX, y: event.clientY })
      // Under 24×24 is a click, not a drag. Discarded silently — a toast for every stray
      // click on an armed mode is noise, and the mode is still visibly armed.
      if (isDiscardableRegion(rect)) {
        drawRect(null)
        return
      }
      drawRect(null)
      void open(rect)
    },
    onKey(event) {
      if (event.type !== 'keydown' || event.key !== 'Escape') return false
      if (popover !== null) {
        reset()
        return true
      }
      if (from !== null) {
        // Level 3: cancel the drag in flight, leave the mode armed.
        from = null
        drawRect(null)
        return true
      }
      return false
    },
    exit() {
      token++
      popover?.close()
      popover = null
      from = null
      drawRect(null)
      hint.hide()
    },
  }
}
