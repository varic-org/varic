import { clear, el } from './dom'
import { formatPx, formatSize } from '../capture/measureGeometry'
import type { Box } from '../capture/elementWalk'
import type { Gap, Insets } from '../capture/measureGeometry'
import type { Rect } from '../types/target'

/**
 * The drawing of a measurement. Geometry in, nodes out — every number it renders was computed
 * in `measureGeometry`, so nothing here can invent one.
 *
 * ONE VIEW, REDRAWN WHEN IT CHANGES. It is rendered when the hovered element changes and when
 * a tracked element moves (`trackElements`), never per pointermove — so a kept measurement
 * follows its two elements through a scroll instead of going stale where it was clicked.
 */

export interface MeasureView {
  /** The first element. Omitted from a picked element, whose selection box already marks it. */
  anchor?: Box | null
  /** The second element: dashed with its size while hovered, solid once it is named. */
  candidate?: Box | null
  named?: boolean
  gap?: Gap | null
}

export interface MeasureDraw {
  render(view: MeasureView): void
  reset(): void
}

function place(node: HTMLElement, rect: Rect): HTMLElement {
  node.style.left = `${rect.x}px`
  node.style.top = `${rect.y}px`
  node.style.width = `${rect.w}px`
  node.style.height = `${rect.h}px`
  return node
}

function badge(text: string, kind: 'size' | 'gap' | 'warn', x: number, y: number): HTMLElement {
  const node = el('div', `mbadge mbadge--${kind}`, text)
  node.style.left = `${x}px`
  node.style.top = `${y}px`
  return node
}

function boxRect(box: Box): Rect {
  return { x: box.left, y: box.top, w: box.width, h: box.height }
}

/** The size readout sits above its element, and flips below within 26px of the top (§6.3). */
function sizeBadge(box: Box): HTMLElement {
  const above = box.top - 24
  return badge(formatSize(boxRect(box)), 'size', box.left + box.width / 2, above < 26 ? box.bottom + 4 : above)
}

/** A 2px rule between the facing edges with 12px tick caps, so it reads as a measurement. */
function measuredLine(rect: Rect, axis: 'x' | 'y'): HTMLElement[] {
  const nodes: HTMLElement[] = []
  if (axis === 'x') {
    const y = rect.y + rect.h / 2
    nodes.push(place(el('div', 'mline mline--x'), { x: rect.x, y, w: rect.w, h: 2 }))
    for (const x of [rect.x, rect.x + rect.w]) {
      nodes.push(place(el('div', 'mtick mtick--x'), { x: x - 1, y: y - 5, w: 2, h: 12 }))
    }
  } else {
    const x = rect.x + rect.w / 2
    nodes.push(place(el('div', 'mline mline--y'), { x, y: rect.y, w: 2, h: rect.h }))
    for (const y of [rect.y, rect.y + rect.h]) {
      nodes.push(place(el('div', 'mtick mtick--y'), { x: x - 5, y: y - 1, w: 12, h: 2 }))
    }
  }
  return nodes
}

/**
 * The nested case drawn as four measured lines with four badges (§6.5). This is the padding
 * case, and it is the single most common thing anybody measures.
 */
function insetDrawing(outer: Rect, insets: Insets): HTMLElement[] {
  const inner: Rect = {
    x: outer.x + insets.left,
    y: outer.y + insets.top,
    w: outer.w - insets.left - insets.right,
    h: outer.h - insets.top - insets.bottom,
  }
  const midX = inner.x + inner.w / 2
  const midY = inner.y + inner.h / 2
  const bands: Array<[Rect, 'x' | 'y', number]> = [
    [{ x: midX, y: outer.y, w: 0, h: insets.top }, 'y', insets.top],
    [{ x: inner.x + inner.w, y: midY, w: insets.right, h: 0 }, 'x', insets.right],
    [{ x: midX, y: inner.y + inner.h, w: 0, h: insets.bottom }, 'y', insets.bottom],
    [{ x: outer.x, y: midY, w: insets.left, h: 0 }, 'x', insets.left],
  ]
  const nodes: HTMLElement[] = []
  for (const [band, axis, value] of bands) {
    if (value <= 0) continue
    nodes.push(...measuredLine(band, axis))
    nodes.push(badge(formatPx(value), 'gap', band.x + band.w / 2, band.y + band.h / 2 - 10))
  }
  return nodes
}

function gapDrawing(gap: Gap): HTMLElement[] {
  if (gap.kind === 'overlap') return []
  if (gap.kind === 'nested') return insetDrawing(gap.rect, gap.insets)
  const nodes = measuredLine(gap.rect, gap.axis)
  nodes.push(
    badge(formatPx(gap.distance), 'gap', gap.rect.x + gap.rect.w / 2, gap.rect.y + gap.rect.h / 2 - 10),
  )
  return nodes
}

export function createMeasureLayer(layer: HTMLElement): MeasureDraw {
  return {
    render(view) {
      clear(layer)
      if (view.anchor != null) layer.append(place(el('div', 'mbox mbox--anchor'), boxRect(view.anchor)))
      if (view.candidate != null) {
        if (view.named === true) layer.append(place(el('div', 'mbox mbox--anchor'), boxRect(view.candidate)))
        else layer.append(place(el('div', 'mbox mbox--candidate'), boxRect(view.candidate)), sizeBadge(view.candidate))
      }
      if (view.gap == null) return
      if (view.gap.kind === 'overlap' && view.candidate != null) {
        // Named, not silently absent: "overlaps" is a verdict, and an empty space where a
        // number should be reads as the tool failing rather than as an answer.
        layer.append(
          badge('overlaps', 'warn', view.candidate.left + view.candidate.width / 2, view.candidate.top - 24),
        )
        return
      }
      layer.append(...gapDrawing(view.gap))
    },
    reset() {
      clear(layer)
    },
  }
}
