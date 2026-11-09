import { formatPx, insetsOf, snappedGap } from './measureGeometry'
import type { Box } from './elementWalk'
import type { Gap, Insets } from './measureGeometry'
import type { Rect } from '../types/target'

/**
 * What a measurement produces (two Shift-clicks in Pick, since 2026-10-13). Three shapes on
 * the wire — `size` is no longer made here, but stored packets carry it — and every one of them is a FACT the
 * browser read AGAINST A NAMED ELEMENT — a `size` carries the selector of the box it read, a
 * `gap` and an `inset` carry both elements they measured between. That is what makes them
 * `should_be` instructions downstream: the resolver can find the element again.
 *
 * A `marquee` — a rectangle a hand dragged over pixels, with no selector and nothing that
 * could name one — lived here until 2026-08-26 and does not any more. It is a drawing that
 * reports its size, which was Draw's family — it went there as a `RectMark`, and left the
 * extension with Draw on 2026-10-13.
 * Keeping it here made the mode's one promise ("everything in this family is anchored to an
 * element you can point at") false for a quarter of its shapes.
 */

export type MeasureMark =
  | { kind: 'size'; rect: Rect; selector: string; label: string }
  | {
      kind: 'gap'
      axis: 'x' | 'y'
      distance: number
      other: number
      rect: Rect
      from: string
      to: string
      label: string
    }
  | {
      kind: 'inset'
      insets: Insets
      rect: Rect
      outer: string
      inner: string
      label: string
    }

export function insetLabel(insets: Insets): string {
  return [insets.top, insets.right, insets.bottom, insets.left].map(Math.round).join(' / ')
}

/**
 * The two-click measurement. Returns the raw `Gap` verdict alongside the mark so the caller
 * can refuse an overlap (§6.5) without re-deriving why — `null` mark, `overlap` verdict, and
 * the anchor is kept so a second element can be tried without starting over.
 */
export function gapMark(
  a: Box,
  b: Box,
  labels: { a: string; b: string },
): { verdict: Gap; mark: MeasureMark | null } {
  const verdict = snappedGap(a, b)
  if (verdict.kind === 'overlap') return { verdict, mark: null }
  if (verdict.kind === 'nested') {
    const outerIsA = verdict.outerIsFirst
    return {
      verdict,
      mark: {
        kind: 'inset',
        insets: verdict.insets,
        rect: verdict.rect,
        outer: outerIsA ? labels.a : labels.b,
        inner: outerIsA ? labels.b : labels.a,
        label: insetLabel(verdict.insets),
      },
    }
  }
  return {
    verdict,
    mark: {
      kind: 'gap',
      axis: verdict.axis,
      distance: verdict.distance,
      other: verdict.other,
      rect: verdict.rect,
      from: labels.a,
      to: labels.b,
      label: formatPx(verdict.distance),
    },
  }
}

/** Re-exported so the popover can render the padding case without importing the geometry. */
export { insetsOf }

/**
 * The number the SHOULD BE stepper starts from, or null when the mark has no single number
 * to step. A four-sided inset has four, and pre-loading one of them would be a guess about
 * which side the designer meant — the stepper only opens on a mark that has one answer.
 */
export function steppableValue(mark: MeasureMark): number | null {
  if (mark.kind === 'gap') return mark.distance
  return null
}

export const OVERLAP_TOAST = "These two overlap — there's no gap between them to measure."
