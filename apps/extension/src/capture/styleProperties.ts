import { BOX_SIDES } from './longhand'
import { PROPERTY_PRIORITY, SIDED_PROPERTIES, parseValue } from './stepper'
import type { MatchedRule } from '../types/target'

/**
 * Which properties the style popover offers, in which order, and which one is pre-selected.
 *
 * A property with no authored rule anywhere still appears — the designer may want to ADD
 * one — but is sorted last and dimmed, with the title "not set in CSS today". Hiding it
 * would silently make "add a gap" impossible; showing it as if it were authored would lie
 * about what the CSS says. §4.6.
 */

export interface PropertyOption {
  property: string
  /** The resolved value the designer is looking at, e.g. `24px` or `21px 19px`. */
  current: string
  /** True when some readable rule actually declares it. False = "not set in CSS today". */
  authored: boolean
  /** padding/margin only: the four sides, when they differ. */
  sides?: Record<string, string>
  sidesDiffer: boolean
}

export const NOT_AUTHORED_TITLE = 'not set in CSS today'

function authoredProperties(rules: MatchedRule[]): Set<string> {
  const out = new Set<string>()
  for (const rule of rules) {
    if (rule.readable !== true) continue
    for (const property of Object.keys(rule.declarations)) out.add(property)
  }
  return out
}

/** `padding` resolves to four longhands; the popover shows one number when they agree. */
function boxValues(computed: Record<string, string>, property: string): Record<string, string> {
  return Object.fromEntries(BOX_SIDES.map((side) => [side, computed[`${property}-${side}`] ?? '0px']))
}

function shorthandValue(computed: Record<string, string>, property: string): string {
  if (!SIDED_PROPERTIES.includes(property)) return computed[property] ?? ''
  const sides = boxValues(computed, property)
  const unique = [...new Set(Object.values(sides))]
  if (unique.length === 1) return unique[0]
  if (sides.top === sides.bottom && sides.left === sides.right) return `${sides.top} ${sides.right}`
  return `${sides.top} ${sides.right} ${sides.bottom} ${sides.left}`
}

/** A value that carries no change signal: absent, `normal`, `none`, `auto`, or zero. */
export function isMeaningful(value: string, property: string): boolean {
  if (value === '' || value === 'normal' || value === 'none' || value === 'auto') return false
  const parsed = parseValue(value.split(' ')[0], property)
  if (parsed === null) return true
  return parsed.n !== 0
}

/**
 * The property row. Authored-and-non-zero first (in the fixed priority order), then
 * everything else — never filtered away, only demoted.
 */
export function propertyOptions(
  computed: Record<string, string>,
  rules: MatchedRule[],
): PropertyOption[] {
  const authored = authoredProperties(rules)
  const options = PROPERTY_PRIORITY.map((property) => {
    const current = shorthandValue(computed, property)
    const sides = SIDED_PROPERTIES.includes(property) ? boxValues(computed, property) : undefined
    const sidesDiffer = sides !== undefined && new Set(Object.values(sides)).size > 1
    const option: PropertyOption = {
      property,
      current,
      authored:
        authored.has(property) ||
        (sides !== undefined && BOX_SIDES.some((side) => authored.has(`${property}-${side}`))),
      sidesDiffer,
    }
    if (sides !== undefined) option.sides = sides
    return option
  })
  const strong = options.filter((o) => o.authored && isMeaningful(o.current, o.property))
  const weak = options.filter((o) => !(o.authored && isMeaningful(o.current, o.property)))
  return [...strong, ...weak]
}

/** The pre-selected property: the first surviving one, or `gap` when nothing is authored. */
export function defaultProperty(options: PropertyOption[]): string {
  return options[0]?.property ?? 'gap'
}

/** `padding (21px 19px)` — the stepper's label when `all` is chosen over differing sides. */
export function stepperLabel(option: PropertyOption, side: string): string {
  if (side !== 'all') return `${option.property}-${side}`
  if (option.sidesDiffer) return `${option.property} (${option.current})`
  return option.property
}
