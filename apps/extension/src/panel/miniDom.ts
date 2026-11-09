/**
 * A miniature DOM for the panel's Node tests — enough of one to click on.
 *
 * WHY IT EXISTS. vitest here runs in the `node` environment and no DOM package is
 * installed anywhere in this repo, so the click wiring in sessionController.ts — the
 * claim order, the closest() scoping, the focus that must land on the input a repaint
 * just created — was the one part of the session list nothing could execute. A live rename
 * defect — renaming from the listing page did nothing at all — sat exactly there: every
 * pure module around it was green. This parses the REAL strings the
 * renderers build and implements only what the panel's delegated handlers actually use:
 * closest, querySelector(All), getAttribute, matches, focus/select, addEventListener.
 *
 * NOT A BROWSER. Selectors cover the panel's own vocabulary (`tag`, `.class`,
 * `[attr]`, `[attr="v"]`, and compounds of those) and the parser trusts the renderers'
 * discipline — double-quoted attributes, esc()'d text. Anything outside that THROWS
 * rather than quietly matching nothing, because a test double that shrugs is how a
 * click test passes while pinning nothing.
 */

export interface MiniEvent {
  target: MiniElement
  key: string
  preventDefault(): void
}

type Listener = (event: MiniEvent) => void

/** Tags the renderers emit that never take a closing tag. */
const VOID = new Set(['input', 'br', 'img', 'hr'])

export class MiniElement {
  readonly tag: string
  readonly attrs: Record<string, string>
  readonly classes: Set<string>
  readonly children: MiniElement[] = []
  parentElement: MiniElement | null = null
  text = ''
  /** What an input holds — seeded from the value attribute, overwritten by "typing". */
  value = ''
  focused = false
  selected = false
  private listeners = new Map<string, Listener[]>()

  constructor(tag: string, attrs: Record<string, string> = {}) {
    this.tag = tag
    this.attrs = attrs
    this.classes = new Set((attrs.class ?? '').split(/\s+/).filter((c) => c !== ''))
    this.value = attrs.value ?? ''
  }

  getAttribute(name: string): string | null {
    return this.attrs[name] ?? null
  }

  matches(selector: string): boolean {
    return matchesOne(this, selector.trim())
  }

  closest(selector: string): MiniElement | null {
    if (this.matches(selector)) return this
    return this.parentElement === null ? null : this.parentElement.closest(selector)
  }

  querySelector(selector: string): MiniElement | null {
    for (const child of this.children) {
      if (child.matches(selector)) return child
      const hit = child.querySelector(selector)
      if (hit !== null) return hit
    }
    return null
  }

  querySelectorAll(selector: string): MiniElement[] {
    const out: MiniElement[] = []
    for (const child of this.children) {
      if (child.matches(selector)) out.push(child)
      out.push(...child.querySelectorAll(selector))
    }
    return out
  }

  focus(): void {
    this.focused = true
  }

  select(): void {
    this.selected = true
  }

  addEventListener(type: string, listener: Listener): void {
    const had = this.listeners.get(type) ?? []
    had.push(listener)
    this.listeners.set(type, had)
  }

  /** Fire `type` at `target` — the shape the panel's delegated handlers receive. */
  fire(type: string, target: MiniElement, key = ''): void {
    for (const fn of this.listeners.get(type) ?? []) {
      fn({ target, key, preventDefault: () => undefined })
    }
  }

  /** Replace the children — what assigning innerHTML does to the panel's containers. */
  setHtml(html: string): void {
    this.children.length = 0
    parseInto(this, html)
  }

  /** Every piece of text under this element, for asserting what a designer would read. */
  allText(): string {
    return [this.text, ...this.children.map((c) => c.allText())].join('')
  }
}

function matchesOne(el: MiniElement, selector: string): boolean {
  const m = selector.match(/^([a-z][\w-]*)?((?:\.[\w-]+|\[[\w-]+(?:="[^"]*")?\])*)$/)
  if (m === null || (m[1] === undefined && m[2] === '')) {
    throw new Error(`miniDom cannot parse selector: ${selector}`)
  }
  if (m[1] !== undefined && el.tag !== m[1]) return false
  for (const piece of m[2].match(/\.[\w-]+|\[[\w-]+(?:="[^"]*")?\]/g) ?? []) {
    if (piece.startsWith('.')) {
      if (!el.classes.has(piece.slice(1))) return false
    } else {
      const attr = piece.match(/^\[([\w-]+)(?:="([^"]*)")?\]$/) as RegExpMatchArray
      const value = el.getAttribute(attr[1])
      if (value === null) return false
      if (attr[2] !== undefined && value !== attr[2]) return false
    }
  }
  return true
}

function parseInto(root: MiniElement, html: string): void {
  const stack: MiniElement[] = [root]
  for (const token of html.match(/<[^>]+>|[^<]+/g) ?? []) {
    const top = stack[stack.length - 1]
    if (!token.startsWith('<')) {
      top.text += decode(token)
      continue
    }
    if (token.startsWith('<!--')) continue
    if (token.startsWith('</')) {
      if (stack.length === 1) throw new Error(`miniDom: closing tag with nothing open: ${token}`)
      stack.pop()
      continue
    }
    const tag = token.match(/^<([a-z][\w-]*)((?:\s+[\w-]+(?:="[^"]*")?)*)\s*\/?>$/i)
    if (tag === null) throw new Error(`miniDom cannot parse tag: ${token}`)
    const attrs: Record<string, string> = {}
    for (const pair of tag[2].matchAll(/([\w-]+)(?:="([^"]*)")?/g)) {
      attrs[pair[1]] = decode(pair[2] ?? '')
    }
    const el = new MiniElement(tag[1].toLowerCase(), attrs)
    el.parentElement = top
    top.children.push(el)
    if (!VOID.has(el.tag) && !token.endsWith('/>')) stack.push(el)
  }
  if (stack.length !== 1) throw new Error('miniDom: unbalanced markup')
}

/** The five entities esc() writes, undone — numeric entities stay as they are. */
function decode(value: string): string {
  return value
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&amp;/g, '&')
}
