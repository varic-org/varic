import { createKeyer, hashDeclarations } from './ruleKey'

/**
 * The stylesheet half of the Start baseline.
 *
 * TWO measured facts shape this file, both from `docs/CHROME_EXTENSION_SPIKE_RESULTS.md`:
 *
 * 1. **`readable: false` is the main path, not an edge case.** 57 of 184 production sheets
 *    (31%) threw on `.cssRules`, bimodally: 5/5 on stripe.com, 51/85 on linear.app — both
 *    first-party CDNs serving CSS without CORS. On stripe.com this snapshot reads ZERO rules.
 *    So the readability tally is a first-class output, not a footnote: a diff over zero
 *    readable rules must never be reported as "nothing changed".
 * 2. **The cost scales with DECLARATIONS, not sheets or page weight.** stripe.com has 5 sheets
 *    and costs 0.5ms because all 5 are unreadable; github.com has 33 and costs 300ms at 4x CPU
 *    because they hold 140,880 declarations. Every budget here is therefore counted in
 *    declarations, and `declaration_count` rides out on the snapshot so the panel can say why
 *    a baseline took as long as it did.
 */

export interface RuleSnapshot {
  key: string
  sheet: string
  selector: string
  /** AUTHORED declarations, read through CSSStyleDeclaration. Never parsed from text. */
  declarations: Record<string, string>
  hash: number
}

export type UnreadableReason = 'cross_origin' | 'disabled'

export interface SheetReadability {
  sheet: string
  readable: boolean
  reason?: UnreadableReason
}

export interface SheetSnapshot {
  rules: Map<string, RuleSnapshot>
  sheets: SheetReadability[]
  declaration_count: number
  /** True when the declaration budget was passed. Nothing is dropped; it is reported. */
  over_budget: boolean
}

/**
 * Where "this is going to be felt" starts. github.com's 140,880 declarations cost 375.7ms at
 * 4x CPU throttle and 782.6ms at 6x — the far side of the 500ms line the plan itself calls
 * "a different product". 40,000 is roughly notion.com, the last site in the measured set that
 * stays under 200ms on a slow machine.
 *
 * It does NOT truncate. A baseline that silently stopped reading would turn a missed edit into
 * "nothing changed", which is the exact failure the readability tally exists to prevent.
 */
export const DECLARATION_BUDGET = 40000

interface GroupingRule {
  cssRules?: CSSRuleList
}

function isStyleRule(rule: CSSRule): rule is CSSStyleRule {
  return typeof (rule as CSSStyleRule).selectorText === 'string'
}

function childRules(rule: CSSRule): CSSRuleList | null {
  const group = rule as GroupingRule
  return group.cssRules ?? null
}

export function sheetName(sheet: CSSStyleSheet, index: number): string {
  return sheet.href ?? `<inline ${index}>`
}

/**
 * Read a declaration block off a live `CSSStyleDeclaration`.
 *
 * Spike 1b: DevTools writes the inline style attribute whitespace-formatted
 * (`"\n    padding: 30px;\n"`). Going through the CSSOM here — `item(i)` +
 * `getPropertyValue` — is what makes a reformat read as a non-change downstream. Nothing in
 * this feature ever splits a declaration block out of a string.
 */
export function readDeclarations(style: CSSStyleDeclaration): Record<string, string> {
  const out: Record<string, string> = {}
  for (let i = 0; i < style.length; i++) {
    const property = style.item(i)
    out[property] = style.getPropertyValue(property)
  }
  return out
}

function walk(
  rules: CSSRuleList,
  sheet: string,
  snapshot: SheetSnapshot,
  key: (address: { sheet: string; selector: string }) => string,
): void {
  for (let i = 0; i < rules.length; i++) {
    const rule = rules[i]
    const nested = childRules(rule)
    // @media / @supports / @layer / @container. The baseline MUST recurse: the plan's rule
    // counts came from top-level rules only and undercounted github.com by 3x.
    //
    // A STYLE RULE CAN ALSO HAVE `cssRules` — CSS Nesting gave CSSStyleRule its own list,
    // which is present and empty on an ordinary rule in current Chrome. Treating "has
    // cssRules" as "is a grouping rule" therefore skipped EVERY style rule on every real
    // page: the baseline read all the sheets, reported them readable, and extracted zero
    // declarations, so a genuine edit came back as "nothing changed". Found by driving a
    // real browser; every unit test passed because the CSSOM fake does not model nesting.
    // So: recurse when there are children, and STILL read this rule's own declarations.
    if (nested !== null && nested.length > 0) {
      walk(nested, sheet, snapshot, key)
    }
    if (!isStyleRule(rule)) continue
    const declarations = readDeclarations(rule.style)
    snapshot.declaration_count += Object.keys(declarations).length
    const selector = rule.selectorText
    const id = key({ sheet, selector })
    snapshot.rules.set(id, {
      key: id,
      sheet,
      selector,
      declarations,
      hash: hashDeclarations(declarations),
    })
  }
}

export function snapshotSheets(doc: Document = document): SheetSnapshot {
  const snapshot: SheetSnapshot = {
    rules: new Map(),
    sheets: [],
    declaration_count: 0,
    over_budget: false,
  }
  const keyer = createKeyer()
  const sheets = Array.from(doc.styleSheets) as CSSStyleSheet[]
  sheets.forEach((sheet, index) => {
    const name = sheetName(sheet, index)
    if (sheet.disabled) {
      snapshot.sheets.push({ sheet: name, readable: false, reason: 'disabled' })
      return
    }
    let rules: CSSRuleList
    try {
      rules = sheet.cssRules
    } catch {
      // The 31% path.
      snapshot.sheets.push({ sheet: name, readable: false, reason: 'cross_origin' })
      return
    }
    snapshot.sheets.push({ sheet: name, readable: true })
    walk(rules, name, snapshot, keyer)
  })
  snapshot.over_budget = snapshot.declaration_count > DECLARATION_BUDGET
  return snapshot
}
