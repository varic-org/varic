/**
 * A tiny element graph for unit tests. TEST FIXTURE ONLY — nothing in a shipped bundle
 * imports it (no entry point reaches this file, so esbuild never emits it).
 *
 * It exists because the capture logic's interesting parts — which selector wins, where the
 * wrapper walk stops, whether three siblings are the same shape — are decided by OUR code
 * over a handful of element properties, not by Chrome's selector engine. Faking those
 * properties keeps the tests about our decisions. Anything that genuinely needs a real
 * layout engine (hit testing, live preview) is NOT tested here, and the report says so.
 */

export interface FakeSpec {
  tag: string
  attrs?: Record<string, string>
  classes?: string[]
  text?: string
  rect?: { x: number; y: number; w: number; h: number }
  children?: FakeSpec[]
}

export interface FakeElement {
  tagName: string
  className: string
  children: FakeElement[]
  parentElement: FakeElement | null
  textContent: string
  getAttribute(name: string): string | null
  getBoundingClientRect(): { x: number; y: number; width: number; height: number; top: number; left: number; right: number; bottom: number }
  matches(selector: string): boolean
  contains(other: unknown): boolean
  attributes: Array<{ name: string; value: string }>
  childNodes: Array<{ nodeType: number; nodeValue: string | null }>
  ownerDocument: null
  __attrs: Record<string, string>
  __ownText: string
}

function makeRect(r: { x: number; y: number; w: number; h: number }) {
  return {
    x: r.x,
    y: r.y,
    width: r.w,
    height: r.h,
    top: r.y,
    left: r.x,
    right: r.x + r.w,
    bottom: r.y + r.h,
  }
}

/**
 * `matches` covers exactly the shapes our own selector code emits: `tag`, `#id`,
 * `.class`, `[attr="value"]` and concatenations of them. It deliberately does NOT
 * implement combinators — no test may depend on a selector engine we wrote.
 */
function matchesSimple(el: FakeElement, selector: string): boolean {
  if (selector.includes(' ')) throw new Error(`fakeDom.matches: combinators unsupported (${selector})`)
  const parts = selector.match(/[a-z][a-z0-9-]*|#[^.#[:]+|\.[^.#[:]+|\[[^\]]+\]|:nth-of-type\(\d+\)/gi) ?? []
  if (parts.length === 0) return false
  return parts.every((part) => {
    if (part.startsWith('#')) return el.__attrs.id === part.slice(1)
    if (part.startsWith('.')) return el.className.split(/\s+/).includes(part.slice(1))
    if (part.startsWith('[')) {
      const m = /^\[([^=\]]+)(?:="([^"]*)")?\]$/.exec(part)
      if (m === null) return false
      const value = el.__attrs[m[1]]
      if (value === undefined) return false
      return m[2] === undefined || value === m[2]
    }
    if (part.startsWith(':nth-of-type(')) {
      const want = Number(part.slice(13, -1))
      const parent = el.parentElement
      if (parent === null) return want === 1
      return parent.children.filter((c) => c.tagName === el.tagName).indexOf(el) + 1 === want
    }
    return el.tagName.toLowerCase() === part.toLowerCase()
  })
}

export function fake(spec: FakeSpec, parent: FakeElement | null = null): FakeElement {
  const attrs = { ...(spec.attrs ?? {}) }
  if (spec.classes !== undefined) attrs.class = spec.classes.join(' ')
  const el: FakeElement = {
    tagName: spec.tag.toUpperCase(),
    className: attrs.class ?? '',
    children: [],
    parentElement: parent,
    textContent: '',
    attributes: Object.entries(attrs).map(([name, value]) => ({ name, value })),
    childNodes: spec.text === undefined ? [] : [{ nodeType: 3, nodeValue: spec.text }],
    ownerDocument: null,
    __attrs: attrs,
    __ownText: spec.text ?? '',
    getAttribute: (name) => (name in attrs ? attrs[name] : null),
    getBoundingClientRect: () => makeRect(spec.rect ?? { x: 0, y: 0, w: 100, h: 20 }),
    matches: (selector) => matchesSimple(el, selector),
    // Real Elements have it and our code calls it (the overlay excludes its own subtree from
    // every scan). Walking parents is what the DOM does.
    contains: (other) => {
      let cur = other as FakeElement | null
      while (cur !== null && cur !== undefined) {
        if (cur === el) return true
        cur = cur.parentElement
      }
      return false
    },
  }
  el.children = (spec.children ?? []).map((child) => fake(child, el))
  el.textContent = el.__ownText + el.children.map((c) => c.textContent).join('')
  return el
}

/** Depth-first list of the whole tree, so a test can build a uniqueness oracle from it. */
export function flatten(root: FakeElement): FakeElement[] {
  return [root, ...root.children.flatMap(flatten)]
}

/**
 * A real `isUnique` over a fake tree. Supports the two combinators our selector code emits:
 * `a > b` (child) and `a b` (descendant). Nothing else — a test must never depend on a
 * selector engine we wrote.
 */
export function uniquenessOracle(root: FakeElement): (selector: string) => boolean {
  const all = flatten(root)
  return (selector) => {
    const tokens = selector.trim().split(/\s*(>)\s*|\s+/).filter((t) => t !== undefined && t !== '')
    const segments: Array<{ simple: string; child: boolean }> = []
    let child = false
    for (const token of tokens) {
      if (token === '>') {
        child = true
        continue
      }
      segments.push({ simple: token, child })
      child = false
    }
    const matched = all.filter((el) => {
      if (!matchesSimple(el, segments[segments.length - 1].simple)) return false
      let cur: FakeElement | null = el.parentElement
      for (let i = segments.length - 2; i >= 0; i--) {
        const want = segments[i + 1].child
        if (want) {
          if (cur === null || !matchesSimple(cur, segments[i].simple)) return false
          cur = cur.parentElement
          continue
        }
        while (cur !== null && !matchesSimple(cur, segments[i].simple)) cur = cur.parentElement
        if (cur === null) return false
        cur = cur.parentElement
      }
      return true
    })
    return matched.length === 1
  }
}

/** The cast every test needs once. The fake satisfies the slice of Element our code reads. */
export function asElement(el: FakeElement): Element {
  return el as unknown as Element
}
