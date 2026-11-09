/**
 * Shorthand -> longhand expansion.
 *
 * The resolver has to find `p-7` (or `padding: 28px 22px`) in source, so the packet keeps
 * BOTH the authored shorthand and its expansion: a matched rule that says `padding: 28px`
 * and a computed style that says `padding-left: 28px` are the same fact spelled two ways,
 * and only one of them can be diffed against a per-side edit.
 *
 * Expansion is deliberately conservative. Anything with a `/` (the `border-radius` elliptical
 * form, the `font` shorthand's line-height), a `var()`, or a value count outside 1-4 is left
 * alone rather than guessed at: a wrong expansion is indistinguishable from an authored
 * value once it is in the packet.
 */

export const BOX_SIDES = ['top', 'right', 'bottom', 'left'] as const
export type BoxSide = (typeof BOX_SIDES)[number]

const CORNERS = ['top-left', 'top-right', 'bottom-right', 'bottom-left']

/**
 * Split a CSS value on top-level whitespace, keeping `calc(1px + 2px)` and `var(--x, 1px)`
 * whole. A naive `.split(/\s+/)` shreds both, and both are extremely common.
 */
export function splitValues(value: string): string[] {
  const out: string[] = []
  let depth = 0
  let current = ''
  for (const ch of value.trim()) {
    if (ch === '(') depth++
    if (ch === ')') depth--
    if (depth === 0 && /\s/.test(ch)) {
      if (current !== '') out.push(current)
      current = ''
      continue
    }
    current += ch
  }
  if (current !== '') out.push(current)
  return out
}

/** CSS's 1-2-3-4 rule: `a` / `a b` / `a b c` / `a b c d` -> top right bottom left. */
export function expandBox(values: string[]): Record<BoxSide, string> | null {
  const [a, b, c, d] = values
  switch (values.length) {
    case 1:
      return { top: a, right: a, bottom: a, left: a }
    case 2:
      return { top: a, right: b, bottom: a, left: b }
    case 3:
      return { top: a, right: b, bottom: c, left: b }
    case 4:
      return { top: a, right: b, bottom: c, left: d }
    default:
      return null
  }
}

export function expandDeclaration(property: string, value: string): Record<string, string> {
  const identity = { [property]: value }
  if (value.includes('/')) return identity
  const parts = splitValues(value)

  if (property === 'padding' || property === 'margin') {
    const box = expandBox(parts)
    if (box === null) return identity
    return {
      ...identity,
      ...Object.fromEntries(BOX_SIDES.map((side) => [`${property}-${side}`, box[side]])),
    }
  }

  if (property === 'gap') {
    if (parts.length === 1) return { ...identity, 'row-gap': parts[0], 'column-gap': parts[0] }
    if (parts.length === 2) return { ...identity, 'row-gap': parts[0], 'column-gap': parts[1] }
    return identity
  }

  if (property === 'border-radius') {
    const box = expandBox(parts)
    if (box === null) return identity
    const values = [box.top, box.right, box.bottom, box.left]
    return {
      ...identity,
      ...Object.fromEntries(CORNERS.map((corner, i) => [`border-${corner}-radius`, values[i]])),
    }
  }

  return identity
}

/** Expand a whole declaration block. Authored longhands always beat an expansion. */
export function expandBlock(declarations: Record<string, string>): Record<string, string> {
  const out: Record<string, string> = {}
  for (const [property, value] of Object.entries(declarations)) {
    Object.assign(out, expandDeclaration(property, value))
  }
  Object.assign(out, declarations)
  return out
}
