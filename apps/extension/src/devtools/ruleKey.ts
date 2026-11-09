/**
 * The identity a rule keeps across two snapshots.
 *
 * NOT the index path. The obvious key — `sheet 3 / rule 12` — is wrong on any page whose own
 * JavaScript inserts rules at runtime, which is every styled-components and emotion app: one
 * `insertRule` at position 0 shifts every index below it and the diff reports the entire
 * stylesheet as changed. The designer edited one padding value and the packet claims 2,000
 * rules moved.
 *
 * So the key is `sheet || selector || ordinal-among-rules-with-that-selector-in-that-sheet`.
 * Insertions elsewhere in the sheet do not disturb it, and a duplicated selector (the `.btn`
 * declared twice that CSS cascades over) still gets two distinct keys in source order.
 *
 * The cost of this choice, stated because it is invisible otherwise: **editing a SELECTOR in
 * DevTools reads as one rule removed and another added, never as a change.** That is the
 * honest reading — a renamed selector is not the same rule with a different name, and we have
 * no evidence which of the two it was. §6 only ever promised value edits.
 */

export interface RuleAddress {
  sheet: string
  selector: string
}

/** Counts ordinals as it goes, so a caller enumerating a sheet just calls it per rule. */
export function createKeyer(): (address: RuleAddress) => string {
  const seen = new Map<string, number>()
  return ({ sheet, selector }) => {
    const base = `${sheet}||${selector}`
    const ordinal = seen.get(base) ?? 0
    seen.set(base, ordinal + 1)
    return `${base}||${ordinal}`
  }
}

/** Reads the selector back out of a key. The `||` separator is not legal in a selector. */
export function selectorOfKey(key: string): string {
  return key.split('||')[1] ?? ''
}

export function sheetOfKey(key: string): string {
  return key.split('||')[0] ?? ''
}

/**
 * A cheap 32-bit content hash. The diff compares hashes before it compares maps: on
 * github.com that is 34,831 integer compares instead of 34,831 object walks, and the maps are
 * only touched for the handful that differ.
 */
export function hashDeclarations(declarations: Record<string, string>): number {
  let h = 2166136261
  for (const property of Object.keys(declarations).sort()) {
    for (const ch of `${property}:${declarations[property]};`) {
      h ^= ch.charCodeAt(0)
      h = Math.imul(h, 16777619)
    }
  }
  return h >>> 0
}
