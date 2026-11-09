import { expandBlock } from '../capture/longhand'

/**
 * Two declaration blocks in, one list of changes out. The whole feature narrows to this
 * function, so it is pure, it takes maps rather than text, and it never sees a string it has
 * to parse — the maps always come off a `CSSStyleDeclaration` (spike 1b).
 *
 * §6.2 wants TWO answers from one diff and they are not the same answer:
 *
 * - **authored** — `padding: 21px 19px -> 28px 22px`. This is what goes in the PR, because the
 *   resolver has to find `padding` (or `p-7`) in source, not four longhands that appear nowhere.
 * - **effective** — the same edit expanded to `padding-left: 19px -> 22px` and friends. This is
 *   what makes a shorthand edit comparable with a longhand one. Without it, a baseline of
 *   `padding: 10px` against a capture of `padding-left: 20px` reads as "one property added" and
 *   the fact that the left padding doubled is nowhere in the packet.
 */

export type ChangeKind = 'added' | 'removed' | 'changed'

export interface DeclarationChange {
  property: string
  kind: ChangeKind
  /** Empty string on `added` — the property had no value, which is not the same as `''`. */
  from: string
  /** Empty string on `removed`. */
  to: string
}

export interface DeclarationDiff {
  authored: DeclarationChange[]
  effective: DeclarationChange[]
  changed: boolean
}

function diffMaps(
  before: Record<string, string>,
  after: Record<string, string>,
): DeclarationChange[] {
  const out: DeclarationChange[] = []
  const properties = new Set([...Object.keys(before), ...Object.keys(after)])
  for (const property of [...properties].sort()) {
    const from = before[property]
    const to = after[property]
    if (from === to) continue
    if (from === undefined) out.push({ property, kind: 'added', from: '', to })
    else if (to === undefined) out.push({ property, kind: 'removed', from, to: '' })
    else out.push({ property, kind: 'changed', from, to })
  }
  return out
}

export function diffDeclarations(
  before: Record<string, string>,
  after: Record<string, string>,
): DeclarationDiff {
  const authored = diffMaps(before, after)
  const effective = diffMaps(expandBlock(before), expandBlock(after))
  // `changed` follows the AUTHORED list, and deliberately not the effective one. An expansion
  // is our inference; an authored difference is the browser's fact. A rule whose authored
  // block is identical did not change, whatever a shorthand expansion makes of it.
  return { authored, effective, changed: authored.length > 0 }
}

/** `padding 21px 19px -> 28px 22px` — the one-line form the panel and the PR body both use. */
export function describeChange(change: DeclarationChange): string {
  if (change.kind === 'added') return `${change.property} added: ${change.to}`
  if (change.kind === 'removed') return `${change.property} removed (was ${change.from})`
  return `${change.property} ${change.from} -> ${change.to}`
}

/**
 * The properties an entry is ABOUT, for deduplication and for the panel's summary line.
 * Authored first: a `padding` edit is one property to a human, not four.
 */
export function changedProperties(diff: DeclarationDiff): string[] {
  return diff.authored.map((change) => change.property)
}
