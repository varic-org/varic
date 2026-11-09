import type { Selectors } from '../types/target'

/**
 * Selector generation for a picked element.
 *
 * Uniqueness is INJECTED rather than read off `document` so the ranking logic is testable
 * without a DOM engine: production passes `(s) => doc.querySelectorAll(s).length === 1`,
 * a test passes an explicit oracle. The thing worth pinning is which candidate wins and in
 * what order — not whether Chrome's selector engine works.
 */
export interface SelectorOptions {
  isUnique(selector: string): boolean
  /** How many ancestors a `css` path may climb before giving up and staying ambiguous. */
  maxDepth?: number
}

const DEFAULT_MAX_DEPTH = 8

/**
 * Attributes a DIFFERENT build of the page is likely to still carry, best first. Class
 * names are deliberately absent: a hashed CSS-Modules class is stable within one build and
 * meaningless across two, which is the exact failure `css_stable` exists to avoid.
 */
export const STABLE_ATTRIBUTES = [
  'data-testid',
  'data-test-id',
  'data-test',
  'data-cy',
  'data-qa',
  'data-automation-id',
]

/** Classes that are obviously per-build noise. Kept out of `css` so a path survives a deploy. */
const HASHED_CLASS = /^(?:[a-z0-9_-]*[_-])?[a-f0-9]{6,}$/i
const CSS_MODULE_CLASS = /^[A-Za-z][\w-]*__[\w-]+___[\w-]+$/

export function isVolatileClass(name: string): boolean {
  return HASHED_CLASS.test(name) || CSS_MODULE_CLASS.test(name)
}

/** CSS identifier escaping. Not `CSS.escape` — that is absent from a plain Node test run. */
export function escapeIdent(value: string): string {
  let out = ''
  for (let i = 0; i < value.length; i++) {
    const ch = value[i]
    const code = value.charCodeAt(i)
    if (i === 0 && code >= 0x30 && code <= 0x39) {
      out += '\\3' + ch + ' '
      continue
    }
    if (/[A-Za-z0-9_-]/.test(ch) || code > 0x7f) out += ch
    else out += '\\' + ch
  }
  return out
}

function escapeAttrValue(value: string): string {
  return value.replace(/\\/g, '\\\\').replace(/"/g, '\\"')
}

function tag(el: Element): string {
  return el.tagName.toLowerCase()
}

function classList(el: Element): string[] {
  const raw = typeof el.className === 'string' ? el.className : (el.getAttribute('class') ?? '')
  return raw.split(/\s+/).filter((c) => c.length > 0)
}

/**
 * The element's own stable handle — id, then a test attribute, then an aria pair. Absent
 * (null) rather than a guess: a `css_stable` that does not survive a rebuild is worse than
 * none, because the consumer cannot tell it apart from one that does.
 */
export function stableToken(el: Element): string | null {
  const id = el.getAttribute('id')
  if (id !== null && id !== '' && !isVolatileClass(id)) return `#${escapeIdent(id)}`
  for (const attr of STABLE_ATTRIBUTES) {
    const value = el.getAttribute(attr)
    if (value !== null && value !== '') return `[${attr}="${escapeAttrValue(value)}"]`
  }
  const role = el.getAttribute('role')
  const label = el.getAttribute('aria-label')
  if (role !== null && role !== '' && label !== null && label !== '') {
    return `${tag(el)}[role="${escapeAttrValue(role)}"][aria-label="${escapeAttrValue(label)}"]`
  }
  return null
}

/** Position among same-tag element siblings, 1-based, as `:nth-of-type` counts it. */
export function nthOfType(el: Element): number {
  const parent = el.parentElement
  if (parent === null) return 1
  let n = 0
  for (const child of Array.from(parent.children)) {
    if (child.tagName === el.tagName) {
      n++
      if (child === el) return n
    }
  }
  return n
}

/** One path segment: the most specific spelling of THIS element, ignoring its ancestors. */
export function segmentFor(el: Element): string {
  const token = stableToken(el)
  if (token !== null) return token
  const classes = classList(el).filter((c) => !isVolatileClass(c))
  if (classes.length > 0) {
    return tag(el) + classes.slice(0, 3).map((c) => '.' + escapeIdent(c)).join('')
  }
  return `${tag(el)}:nth-of-type(${nthOfType(el)})`
}

function ancestors(el: Element, maxDepth: number): Element[] {
  const out: Element[] = []
  let cur = el.parentElement
  while (cur !== null && out.length < maxDepth && tag(cur) !== 'html') {
    out.push(cur)
    cur = cur.parentElement
  }
  return out
}

/**
 * A `css` selector for THIS build of the page. Climbs one ancestor at a time until the path
 * is unique, and stops when it runs out of ancestors — returning the best ambiguous path
 * rather than nothing, because an ambiguous selector plus `siblings.count` is still usable
 * evidence and an empty string is not.
 */
export function buildCss(el: Element, opts: SelectorOptions): string {
  const maxDepth = opts.maxDepth ?? DEFAULT_MAX_DEPTH
  let path = segmentFor(el)
  if (opts.isUnique(path)) return path
  for (const ancestor of ancestors(el, maxDepth)) {
    path = `${segmentFor(ancestor)} > ${path}`
    if (opts.isUnique(path)) return path
  }
  return path
}

/**
 * `css_stable` is built ONLY from id / data-* / aria (schema rule). The element itself must
 * carry a token: an ancestor-only selector identifies the ancestor, not the element. When
 * the element's own token is not unique one stable ancestor is allowed as a prefix; past
 * that the key is ABSENT, never an empty string.
 */
export function buildStable(el: Element, opts: SelectorOptions): string | undefined {
  const own = stableToken(el)
  if (own === null) return undefined
  if (opts.isUnique(own)) return own
  for (const ancestor of ancestors(el, opts.maxDepth ?? DEFAULT_MAX_DEPTH)) {
    const token = stableToken(ancestor)
    if (token === null) continue
    const path = `${token} ${own}`
    if (opts.isUnique(path)) return path
    return undefined
  }
  return undefined
}

export function buildXPath(el: Element): string {
  const parts: string[] = []
  let cur: Element | null = el
  while (cur !== null) {
    parts.unshift(`${tag(cur)}[${nthOfType(cur)}]`)
    cur = cur.parentElement
  }
  return '/' + parts.join('/')
}

export function ariaOf(el: Element): { role?: string; name?: string } | undefined {
  const role = el.getAttribute('role') ?? undefined
  const name = el.getAttribute('aria-label') ?? undefined
  if (role === undefined && name === undefined) return undefined
  const out: { role?: string; name?: string } = {}
  if (role !== undefined) out.role = role
  if (name !== undefined) out.name = name
  return out
}

export function buildSelectors(el: Element, opts: SelectorOptions): Selectors {
  const selectors: Selectors = { css: buildCss(el, opts) }
  const stable = buildStable(el, opts)
  if (stable !== undefined) selectors.css_stable = stable
  selectors.xpath = buildXPath(el)
  const aria = ariaOf(el)
  if (aria !== undefined) selectors.aria = aria
  return selectors
}
