/**
 * §6.5 — the browser already answered local-vs-global, so do not make the agent guess.
 *
 * | Observed | Means | Scope |
 * |---|---|---|
 * | The inline `style` attribute changed | They edited `element.style` | THIS ELEMENT ONLY |
 * | A stylesheet rule changed | They edited a rule | SHARED — and the match count says how |
 *
 * The count is the load-bearing half. `.plan { padding }` matching 3 elements and matching 400
 * are the same fact to a diff and completely different instructions to a resolver: one is a
 * card, the other is a Tailwind utility and editing it changes the whole product (§6.7).
 */

export type ChangeSource = 'inline' | 'rule'

export type ScopeVerdict = 'this_element_only' | 'shared_small' | 'shared_wide'

/**
 * Where "shared" becomes "you are about to change the design system". Not a measurement — a
 * threshold chosen so a card grid (3-12) reads as local and a utility class does not. It is
 * used only to pick warning copy; the exact count always ships alongside it.
 */
export const WIDE_MATCH_THRESHOLD = 25

export interface ScopeSignal {
  source: ChangeSource
  verdict: ScopeVerdict
  /** Elements the changed selector matches on this page RIGHT NOW. 1 for an inline edit. */
  matched_count: number
  /** How many of those the packet actually carries as full targets. */
  captured_count: number
  /** The default the panel pre-selects. An inline edit has no scope question to ask. */
  applies_to: 'one' | 'all'
  summary: string
}

export interface ScopeInput {
  source: ChangeSource
  matched_count: number
  captured_count: number
}

export function scopeSignalOf(input: ScopeInput): ScopeSignal {
  const { source, matched_count: matched, captured_count: captured } = input
  if (source === 'inline') {
    return {
      source,
      verdict: 'this_element_only',
      matched_count: 1,
      captured_count: captured,
      applies_to: 'one',
      summary: 'inline · 1 element',
    }
  }
  const verdict: ScopeVerdict = matched >= WIDE_MATCH_THRESHOLD ? 'shared_wide' : 'shared_small'
  return {
    source,
    verdict,
    matched_count: matched,
    captured_count: captured,
    // Editing a rule IS the instruction "change all of them". The default follows the act;
    // the badge states the count so the designer can override it knowing the number.
    applies_to: 'all',
    summary: `rule · ${matched} element${matched === 1 ? '' : 's'}`,
  }
}

/** The sentence shown when a rule edit reaches far enough to be a different decision. */
export function wideScopeWarning(signal: ScopeSignal): string | null {
  if (signal.verdict !== 'shared_wide') return null
  return (
    `This rule styles ${signal.matched_count} elements on this page alone. Changing it in the ` +
    'code changes all of them — if you meant just the one you were looking at, pick that one ' +
    'instead.'
  )
}
