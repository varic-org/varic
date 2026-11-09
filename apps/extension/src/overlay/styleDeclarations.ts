import type { StyleChange, StyleDeclaration } from '../capture/pickEntry'

/**
 * Which declarations a mark carries, given everything the designer touched.
 *
 * PURE, AND SPLIT OUT FOR THAT REASON. The popover itself builds DOM, and this suite runs in
 * `node` with no renderer — so the decision that actually matters (which properties end up in
 * the mark, and what the flat summary fields say) lives here where a test can reach it, the
 * same way `draftSummary` and `changeList` are split from the panel.
 *
 * THE BUG IT ENCODES. The popover used to hold ONE property: switching to another reverted
 * the preview and re-read the element, so padding-then-margin submitted only the margin, with
 * nothing saying the padding had been dropped. Every touched property comes through here now.
 */
export interface EditView {
  property: string
  /** 'all' or one box side. Absent for properties that have no sides. */
  side?: string
  from: string
  to: string
  delta: number
}

export function declarationsFrom(
  stepped: EditView[],
  manual: [string, string][],
): StyleChange | null {
  const changed = stepped.filter((e) => e.from !== e.to)
  const manualDecls: StyleDeclaration[] = manual.map(([property, to]) => ({
    property,
    // NO `from`. The element had no such value, and inventing one would put a
    // before-and-after into the pull request body that never existed.
    from: '',
    to,
    delta: 0,
    manual: true,
  }))
  if (changed.length === 0 && manualDecls.length === 0) return null

  const declarations: StyleDeclaration[] = [
    ...changed.map((e) => {
      const d: StyleDeclaration = { property: e.property, from: e.from, to: e.to, delta: e.delta }
      if (e.side !== undefined) d.side = e.side
      return d
    }),
    ...manualDecls,
  ]
  // The flat fields mirror the FIRST declaration. Every reader that predates the list uses
  // them, so dropping them to make room would blank the summary line on marks that had one.
  const first = declarations[0]
  const change: StyleChange = {
    kind: 'style',
    property: first.property,
    from: first.from,
    to: first.to,
    delta: first.delta,
    declarations,
  }
  if (first.side !== undefined) change.side = first.side
  return change
}
