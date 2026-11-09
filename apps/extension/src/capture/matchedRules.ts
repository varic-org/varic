import { expandBlock } from './longhand'
import type { MatchedRule } from '../types/target'

/**
 * The authored CSS behind an element.
 *
 * `readable: false` is the main path, not an edge case. Measured 2026-08-21 across nine
 * production sites: 57 of 184 sheets (31%) threw `SecurityError` on `.cssRules`, and
 * bimodally — 5/5 on stripe.com, 51/85 on linear.app, both first-party CDNs serving CSS
 * without CORS. The predicate is CORS, not origin. Without the explicit marker, "no rule
 * matched" and "I was not allowed to look" are indistinguishable, which is the single most
 * likely source of a confidently-wrong diff.
 */

/** Caps. Every one of them reports its overflow — see `MatchedRulesResult.truncated_count`. */
export const MAX_RULES = 40
export const MAX_DECLARATIONS = 80
export const MAX_SELECTOR_CHARS = 240

export interface MatchedRulesResult {
  rules: MatchedRule[]
  /** Rules that matched but did not fit under MAX_RULES. 0 when nothing was dropped. */
  truncated_count: number
  truncated: boolean
}

/**
 * CSS specificity as [id, class, type].
 *
 * Deliberately a lightweight counter, not a parser: it strips strings, attribute values and
 * `:not(...)`-style argument lists first so their contents cannot be miscounted, then counts
 * what is left. It is right for the selectors real stylesheets contain and it never throws,
 * which matters more here than being right about `:nth-child(2n of .a)`.
 */
const PSEUDO_ELEMENT = '\uE000'

export function specificity(selector: string): [number, number, number] {
  const cleaned = selector
    .replace(/\\./g, '')
    .replace(/"[^"]*"|'[^']*'/g, '""')
    // A pseudo-element becomes a sentinel rather than a word: a placeholder made of letters
    // is itself matched by the type-selector pattern below and counted twice. The sentinel
    // is a private-use codepoint, not a control character, because a control character in a
    // regex literal is an ESLint error (`no-control-regex`) for good reasons of its own.
    .replace(/::[a-z-]+(\([^)]*\))?/gi, ` ${PSEUDO_ELEMENT} `)
  const ids = (cleaned.match(/#[\w-]+/g) ?? []).length
  const attributes = (cleaned.match(/\[[^\]]*\]/g) ?? []).length
  const classes = (cleaned.match(/\.[\w-]+/g) ?? []).length
  const pseudoClasses = (cleaned.match(/:(?!:)[a-z-]+/gi) ?? []).length
  const types =
    (cleaned
      .replace(/\[[^\]]*\]/g, ' ')
      .split(PSEUDO_ELEMENT)
      .join(' ')
      .match(/(^|[\s>+~(,])([a-z][\w-]*)/gi) ?? []).length + cleaned.split(PSEUDO_ELEMENT).length - 1
  return [ids, classes + attributes + pseudoClasses, types]
}

function sheetName(sheet: CSSStyleSheet): string {
  return sheet.href ?? '<inline>'
}

function declarationsOf(style: CSSStyleDeclaration): Record<string, string> {
  const out: Record<string, string> = {}
  const length = Math.min(style.length, MAX_DECLARATIONS)
  for (let i = 0; i < length; i++) {
    const property = style.item(i)
    out[property] = style.getPropertyValue(property)
  }
  return expandBlock(out)
}

/**
 * Split a rule's selector list and keep only the branches that match the element. A rule
 * written `.a, .b, .c` matched via `.b` should not tell the resolver to go looking for `.a`.
 */
function matchingBranches(el: Element, selectorText: string): string[] {
  return selectorText
    .split(',')
    .map((s) => s.trim())
    .filter((s) => {
      if (s === '' || s.length > MAX_SELECTOR_CHARS) return false
      try {
        return el.matches(s)
      } catch {
        // An `:is()`/`:has()` form this Chrome cannot parse. Skipping it loses a rule;
        // throwing loses the whole stylesheet.
        return false
      }
    })
}

function isStyleRule(rule: CSSRule): rule is CSSStyleRule {
  return typeof (rule as CSSStyleRule).selectorText === 'string'
}

function collectFromSheet(el: Element, sheet: CSSStyleSheet, out: MatchedRule[]): number {
  let dropped = 0
  let rules: CSSRuleList
  try {
    rules = sheet.cssRules
  } catch {
    // The 31% path. `reason` is 'cross_origin' because that is what a SecurityError on
    // .cssRules means in practice; 'disabled' is reported separately below.
    out.push({ sheet: sheetName(sheet), readable: false, reason: 'cross_origin' })
    return 0
  }
  for (let i = 0; i < rules.length; i++) {
    const rule = rules[i]
    if (!isStyleRule(rule)) continue
    const branches = matchingBranches(el, rule.selectorText)
    if (branches.length === 0) continue
    if (out.length >= MAX_RULES) {
      dropped++
      continue
    }
    out.push({
      sheet: sheetName(sheet),
      readable: true,
      selector: branches.join(', '),
      specificity: branches
        .map(specificity)
        .reduce((a, b) => (a[0] * 10000 + a[1] * 100 + a[2] >= b[0] * 10000 + b[1] * 100 + b[2] ? a : b)),
      declarations: declarationsOf(rule.style),
    })
  }
  return dropped
}

export function collectMatchedRules(el: Element, doc: Document = document): MatchedRulesResult {
  const rules: MatchedRule[] = []
  let dropped = 0
  const sheets = Array.from(doc.styleSheets) as CSSStyleSheet[]
  for (const sheet of sheets) {
    if (sheet.disabled) {
      rules.push({ sheet: sheetName(sheet), readable: false, reason: 'disabled' })
      continue
    }
    dropped += collectFromSheet(el, sheet, rules)
  }
  return { rules, truncated_count: dropped, truncated: dropped > 0 }
}

/**
 * True when the element is readable but its styling is not — every sheet that could have
 * matched refused to be read. Drives the STYLES HIDDEN degradation (§8): a spacing change
 * against an unreadable stylesheet is a guess, and saying so is the whole point.
 */
export function stylesAreHidden(result: MatchedRulesResult): boolean {
  if (result.rules.length === 0) return false
  return result.rules.every((rule) => rule.readable === false)
}

/** The host of the first unreadable sheet — `{host}` in the STYLES HIDDEN copy. */
export function unreadableHost(result: MatchedRulesResult): string {
  const blocked = result.rules.find((rule) => rule.readable === false)
  if (blocked === undefined) return 'another site'
  try {
    return new URL(blocked.sheet).host
  } catch {
    return blocked.sheet
  }
}
