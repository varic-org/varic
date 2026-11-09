/**
 * The stepper. The tool states what IS; the human states what SHOULD BE.
 *
 * There is no free-text numeric field in this mode and none may be added — a typed number
 * is a guess, and the entire reason Pick exists is to stop designers guessing numbers. So
 * every value the designer can produce comes out of this table.
 *
 * Increments are CHROME_EXTENSION_CAPTURE_SPEC §4.6, verbatim.
 */

export type Modifier = 'none' | 'fine' | 'coarse'

export interface Increment {
  step: number
  fine: number
  coarse: number
  min: number
  max: number
  unit: string
  /** Decimal places the formatted value keeps. Drives both display and the packet string. */
  precision: number
}

export const INCREMENTS: Record<string, Increment> = {
  gap: { step: 4, fine: 1, coarse: 8, min: 0, max: 512, unit: 'px', precision: 0 },
  padding: { step: 4, fine: 1, coarse: 8, min: 0, max: 512, unit: 'px', precision: 0 },
  margin: { step: 4, fine: 1, coarse: 8, min: 0, max: 512, unit: 'px', precision: 0 },
  width: { step: 4, fine: 1, coarse: 8, min: 0, max: 512, unit: 'px', precision: 0 },
  height: { step: 4, fine: 1, coarse: 8, min: 0, max: 512, unit: 'px', precision: 0 },
  'border-radius': { step: 2, fine: 1, coarse: 8, min: 0, max: 64, unit: 'px', precision: 0 },
  'font-size': { step: 1, fine: 0.5, coarse: 4, min: 8, max: 128, unit: 'px', precision: 1 },
  'line-height': { step: 0.05, fine: 0.01, coarse: 0.25, min: 0.8, max: 3, unit: '', precision: 2 },
  'letter-spacing': { step: 0.01, fine: 0.005, coarse: 0.05, min: -0.1, max: 0.5, unit: 'em', precision: 3 },
  // No fine/coarse: the weight axis has nine stops and a half-stop is not a weight.
  'font-weight': { step: 100, fine: 100, coarse: 100, min: 100, max: 900, unit: '', precision: 0 },
  opacity: { step: 5, fine: 1, coarse: 25, min: 0, max: 100, unit: '%', precision: 0 },
}

/**
 * Offered in this fixed order (§4.6). The first property the element actually has an
 * authored, non-zero value for is pre-selected; the rest still appear, because the designer
 * may want to ADD a property that is not set today.
 */
export const PROPERTY_PRIORITY = [
  'gap',
  'padding',
  'margin',
  'font-size',
  'line-height',
  'border-radius',
  'width',
  'height',
  'font-weight',
  'letter-spacing',
  'opacity',
]

/** Only these two get a per-side control; everything else is one number. */
export const SIDED_PROPERTIES = ['padding', 'margin']

/** Hold-to-repeat: 400ms before the first repeat, 60ms between, 30ms after a further 1s. */
export const HOLD = { delayMs: 400, intervalMs: 60, accelerateAfterMs: 1000, fastIntervalMs: 30 }

export function incrementFor(property: string): Increment {
  return INCREMENTS[property] ?? INCREMENTS.gap
}

export function amountFor(property: string, modifier: Modifier): number {
  const inc = incrementFor(property)
  if (modifier === 'fine') return inc.fine
  if (modifier === 'coarse') return inc.coarse
  return inc.step
}

export interface NumericValue {
  n: number
  unit: string
}

/**
 * Read a computed value into the stepper's own scale.
 *
 * `opacity` is the one conversion: CSS reports `0.8`, the stepper works in whole percent,
 * and mixing the two is how a single tap turns 80% into 8000%. Everything else is read in
 * its own unit; a `%` or `rem` value is returned WITH that unit so the caller can refuse to
 * step it rather than silently reinterpreting it as px.
 */
export function parseValue(raw: string, property: string): NumericValue | null {
  const text = raw.trim()
  const m = /^(-?\d*\.?\d+)\s*(px|em|rem|%|pt|vh|vw)?$/.exec(text)
  if (m === null) return null
  const n = Number(m[1])
  if (!Number.isFinite(n)) return null
  const unit = m[2] ?? ''
  if (property === 'opacity') return { n: Math.round(n * 100), unit: '%' }
  return { n, unit }
}

export function formatValue(n: number, property: string): string {
  const inc = incrementFor(property)
  const rounded = Number(n.toFixed(inc.precision))
  return `${rounded}${inc.unit}`
}

/** The value written to the page (and to the packet) — the inverse of parseValue. */
export function toCssValue(n: number, property: string): string {
  if (property === 'opacity') return String(Number((n / 100).toFixed(3)))
  return formatValue(n, property)
}

export function clamp(n: number, property: string): number {
  const inc = incrementFor(property)
  return Math.min(inc.max, Math.max(inc.min, n))
}

export function atClamp(n: number, property: string, direction: 1 | -1): boolean {
  const inc = incrementFor(property)
  return direction === 1 ? n >= inc.max : n <= inc.min
}

/**
 * One step. Rounded to the increment's precision on every step, because 0.05 stepped twenty
 * times in binary floating point is 1.0000000000000007 and the packet would say so.
 */
export function step(
  current: number,
  property: string,
  direction: 1 | -1,
  modifier: Modifier = 'none',
): number {
  const amount = amountFor(property, modifier)
  const inc = incrementFor(property)
  const next = current + amount * direction
  return clamp(Number(next.toFixed(inc.precision)), property)
}

/**
 * Stepping `padding` with `all` selected when the four sides DIFFER moves every side by the
 * same delta and preserves the difference — `21px 19px` stepped by +4 is `25px 23px`, never
 * flattened to one number. Clamping is per side, so a side already at 0 stops while the
 * others keep moving; refusing the whole step because one side is at the floor is worse.
 */
export function stepBox(
  values: number[],
  property: string,
  direction: 1 | -1,
  modifier: Modifier = 'none',
): number[] {
  const amount = amountFor(property, modifier) * direction
  const inc = incrementFor(property)
  return values.map((v) => clamp(Number((v + amount).toFixed(inc.precision)), property))
}

/** The `+8` / `−4` chip. Hidden at delta 0, which is what `null` means here. */
export function deltaLabel(original: number, current: number, property: string): string | null {
  const inc = incrementFor(property)
  const delta = Number((current - original).toFixed(inc.precision))
  if (delta === 0) return null
  return `${delta > 0 ? '+' : '−'}${Math.abs(delta)}`
}
