import { diffDeclarations } from './declarationDiff'
import type { DeclarationDiff } from './declarationDiff'
import type { InlineSnapshot, InlineSweep } from './inlineSnapshot'
import type { SheetSnapshot } from './sheetSnapshot'

/**
 * Diff two STATES — §6.1, and the argument the whole approach rests on.
 *
 * A designer sets 40, then 24, then 20, then settles on 24. **A diff of two states cannot
 * represent the fiddling**, and that is the point: the packet says `16 -> 24` and nothing else.
 * Set the value back to exactly 16 and this correctly reports NOTHING CHANGED. That is not
 * merely cheaper than recording edit events — it is MORE CORRECT, because the intermediate
 * values were never the designer's intent and an event log cannot tell which one was.
 */

export interface RuleChange {
  key: string
  sheet: string
  selector: string
  diff: DeclarationDiff
}

export interface InlineChange {
  index: number
  element: Element
  diff: DeclarationDiff
  /** True when the raw attribute differs but the parsed declarations do not. See below. */
  reformat_only: boolean
}

export interface SheetDiffResult {
  changed: RuleChange[]
  /**
   * Rules that exist only in the capture snapshot. Reported, NEVER turned into a change entry.
   * A DevTools `+` rule is not enumerable, so an appeared rule is almost always the page's own
   * runtime CSS-in-JS inserting itself — attributing that to the designer would put somebody
   * else's styled-component in their pull request.
   */
  appeared: string[]
  /** Rules that vanished. Same reasoning, same treatment. */
  vanished: string[]
}

export function diffSheets(before: SheetSnapshot, after: SheetSnapshot): SheetDiffResult {
  const changed: RuleChange[] = []
  const appeared: string[] = []
  for (const [key, rule] of after.rules) {
    const previous = before.rules.get(key)
    if (previous === undefined) {
      appeared.push(key)
      continue
    }
    // Hash first: 34,831 integer compares instead of 34,831 object walks on github.com. The
    // maps are only walked for the handful that survive this line.
    if (previous.hash === rule.hash) continue
    const diff = diffDeclarations(previous.declarations, rule.declarations)
    if (!diff.changed) continue
    changed.push({ key, sheet: rule.sheet, selector: rule.selector, diff })
  }
  const vanished: string[] = []
  for (const key of before.rules.keys()) {
    if (!after.rules.has(key)) vanished.push(key)
  }
  return { changed, appeared, vanished }
}

function inlineDiffOf(before: InlineSnapshot | undefined, after: InlineSnapshot): InlineChange | null {
  const previousDeclarations = before?.declarations ?? {}
  // The raw attribute is a screen, not the verdict. DevTools rewrites it whitespace-formatted
  // (`"\n    padding: 30px;\n"`, spike 1b), so equal raw text proves equality but different raw
  // text proves nothing at all — the parsed comparison below is the one that decides.
  if (before !== undefined && before.raw === after.raw) return null
  const diff = diffDeclarations(previousDeclarations, after.declarations)
  return {
    index: after.index,
    element: after.element,
    diff,
    reformat_only: !diff.changed,
  }
}

export interface InlineDiffResult {
  changed: InlineChange[]
  /** Attributes DevTools rewrote without changing a value. Counted, never reported as edits. */
  reformatted: number
  /** Elements whose inline style attribute was removed entirely. */
  cleared: Element[]
}

export function diffInline(before: InlineSweep, after: InlineSweep): InlineDiffResult {
  const changed: InlineChange[] = []
  let reformatted = 0
  for (const [element, snapshot] of after.entries) {
    const change = inlineDiffOf(before.entries.get(element), snapshot)
    if (change === null) continue
    if (change.reformat_only) {
      reformatted++
      continue
    }
    changed.push(change)
  }
  const cleared: Element[] = []
  for (const [element, snapshot] of before.entries) {
    if (after.entries.has(element)) continue
    cleared.push(element)
    const diff = diffDeclarations(snapshot.declarations, {})
    if (diff.changed) {
      changed.push({ index: snapshot.index, element, diff, reformat_only: false })
    }
  }
  return { changed, reformatted, cleared }
}
