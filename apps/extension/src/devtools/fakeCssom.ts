/**
 * A tiny CSSOM for unit tests. TEST FIXTURE ONLY — no entry point reaches this file, so
 * esbuild never emits it (same arrangement as `capture/fakeDom.ts`).
 *
 * It models exactly the slice our code reads: `document.styleSheets`, `sheet.disabled`, a
 * `cssRules` getter that can THROW (the 31% cross-origin path, which is the single most
 * important behaviour to be able to test), grouping rules that nest, and a
 * `CSSStyleDeclaration` with `length` / `item` / `getPropertyValue`.
 *
 * WHAT IT DELIBERATELY DOES NOT DO: parse CSS text. Real `CSSStyleDeclaration` normalises
 * `"\n  padding: 30px;\n"` and `"padding:30px"` to the same declaration map — that is Chrome's
 * behaviour, measured in spike 1b, and faking a parser here would be testing a parser we wrote.
 * Tests state the raw attribute and the parsed map SEPARATELY, exactly as the two arrive from
 * the browser, and assert what OUR code does with the pair.
 */

export interface FakeStyle {
  length: number
  item(index: number): string
  getPropertyValue(property: string): string
}

export function fakeStyle(declarations: Record<string, string>): FakeStyle {
  const properties = Object.keys(declarations)
  return {
    length: properties.length,
    item: (index) => properties[index] ?? '',
    getPropertyValue: (property) => declarations[property] ?? '',
  }
}

export interface FakeRuleSpec {
  selector?: string
  declarations?: Record<string, string>
  /** An @media / @supports / @layer block. */
  group?: FakeRuleSpec[]
}

export interface FakeSheetSpec {
  href?: string
  disabled?: boolean
  /** Set to make `.cssRules` throw, the way a cross-origin sheet without CORS does. */
  blocked?: boolean
  rules?: FakeRuleSpec[]
}

function buildRules(specs: FakeRuleSpec[]): unknown[] {
  return specs.map((spec) => {
    if (spec.group !== undefined) {
      const nested = buildRules(spec.group)
      return { cssRules: Object.assign(nested, { length: nested.length }) }
    }
    return {
      selectorText: spec.selector ?? '*',
      style: fakeStyle(spec.declarations ?? {}),
    }
  })
}

export function fakeDocument(sheets: FakeSheetSpec[]): Document {
  const styleSheets = sheets.map((spec) => {
    const rules = buildRules(spec.rules ?? [])
    return {
      href: spec.href ?? null,
      disabled: spec.disabled ?? false,
      get cssRules(): unknown {
        if (spec.blocked === true) throw new Error('SecurityError')
        return Object.assign(rules, { length: rules.length })
      },
    }
  })
  return {
    styleSheets: Object.assign(styleSheets, { length: styleSheets.length }),
  } as unknown as Document
}

export interface FakeInlineSpec {
  /** The `style` attribute verbatim, including whatever whitespace DevTools left in it. */
  raw: string
  /** What the CSSOM makes of it. Stated separately BECAUSE Chrome normalises and we do not. */
  declarations: Record<string, string>
}

/**
 * The spec is held BY REFERENCE and read on every access, so a test can mutate it between the
 * baseline sweep and the capture sweep — which is what actually happens on a page: one element,
 * edited in place. Two separate fake elements would model a DOM replacement instead.
 */
export function fakeInlineElement(spec: FakeInlineSpec): Element {
  return {
    getAttribute: (name: string) => (name === 'style' ? spec.raw : null),
    get style(): FakeStyle {
      return fakeStyle(spec.declarations)
    },
  } as unknown as Element
}

/** A document whose only interesting property is the element list `querySelectorAll('*')` gives. */
export function fakeElementDocument(elements: Element[]): Document {
  return {
    querySelectorAll: () => Object.assign([...elements], { length: elements.length }),
  } as unknown as Document
}
