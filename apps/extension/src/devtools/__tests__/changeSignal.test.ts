import { describe, expect, it } from 'vitest'
import {
  POLL_DECLARATION_BUDGET,
  isOverlayElement,
  observeStyleAttributes,
  relevantRecord,
  sheetCheckFor,
  sheetFingerprint,
} from '../changeSignal'

/**
 * The two ways a DevTools edit becomes a signal, tested apart from the scheduler that spends
 * them (autoCapture.test.ts). What is pinned: a rule edit MOVES the fingerprint, our own
 * overlay NEVER signals, and a heavy page refuses the poll outright.
 */

interface FakeSheet {
  disabled?: boolean
  blocked?: boolean
  texts: string[]
}

/** Just the slice the fingerprint reads: styleSheets -> cssRules -> cssText, throwable. */
function docOf(sheets: FakeSheet[]): Document {
  const styleSheets = sheets.map((spec) => ({
    disabled: spec.disabled ?? false,
    get cssRules(): unknown {
      if (spec.blocked === true) throw new Error('SecurityError')
      const rules = spec.texts.map((cssText) => ({ cssText }))
      return Object.assign(rules, { length: rules.length })
    },
  }))
  return { styleSheets: Object.assign(styleSheets, { length: styleSheets.length }) } as unknown as Document
}

describe('the sheet fingerprint', () => {
  it('moves when a declaration inside a rule changes', () => {
    const before = docOf([{ texts: ['.plan { padding: 21px; }'] }])
    const after = docOf([{ texts: ['.plan { padding: 28px; }'] }])
    expect(sheetFingerprint(before)).not.toBe(sheetFingerprint(after))
  })

  it('holds still while nothing changes', () => {
    const doc = docOf([{ texts: ['.a { x: 1; }', '.b { y: 2; }'] }])
    expect(sheetFingerprint(doc)).toBe(sheetFingerprint(doc))
  })

  it('reads top-level cssText only — a nested edit changes the parent rule`s serialization', () => {
    // A grouping rule's cssText carries its nested content, so no recursion is needed and the
    // per-declaration loop (80% of the baseline's cost) is never paid here.
    const before = docOf([{ texts: ['@media (min-width: 600px) { .a { x: 1; } }'] }])
    const after = docOf([{ texts: ['@media (min-width: 600px) { .a { x: 2; } }'] }])
    expect(sheetFingerprint(before)).not.toBe(sheetFingerprint(after))
  })

  it('skips unreadable and disabled sheets rather than throwing — the 31% path', () => {
    const doc = docOf([
      { blocked: true, texts: [] },
      { disabled: true, texts: ['.gone { x: 1; }'] },
      { texts: ['.a { x: 1; }'] },
    ])
    expect(sheetFingerprint(doc)).toBe(sheetFingerprint(docOf([{ texts: ['.a { x: 1; }'] }])))
  })
})

describe('the poll`s question', () => {
  it('answers yes once per movement, then settles — the debounce coalesces the rest', () => {
    const spec: FakeSheet = { texts: ['.a { x: 1; }'] }
    const doc = docOf([spec])
    const check = sheetCheckFor(100, doc)
    expect(check).not.toBeNull()
    expect(check?.()).toBe(false)
    spec.texts = ['.a { x: 2; }']
    expect(check?.()).toBe(true)
    expect(check?.()).toBe(false)
  })

  it('REFUSES the poll on a page over the declaration budget — §6.6, fatal for polling', () => {
    const doc = docOf([{ texts: ['.a { x: 1; }'] }])
    expect(sheetCheckFor(POLL_DECLARATION_BUDGET + 1, doc)).toBeNull()
    expect(sheetCheckFor(POLL_DECLARATION_BUDGET, doc)).not.toBeNull()
  })
})

describe('our own overlay never signals', () => {
  /**
   * The screenshot path writes an attribute on the overlay host around EVERY shot (the
   * `data-shot` curtain) — an observer that took that for an edit would turn each capture's
   * own shot into the signal for the next capture, a self-sustaining sweep loop on the
   * customer's page.
   */
  it('recognises the host element by its minted tag', () => {
    expect(isOverlayElement({ tagName: 'VARIC-POINTER' })).toBe(true)
    expect(isOverlayElement({ tagName: 'varic-pointer-0a1b2c3d' })).toBe(true)
    expect(isOverlayElement({ tagName: 'DIV' })).toBe(false)
    expect(isOverlayElement({})).toBe(false)
  })

  it('a batch of records signals only when a non-overlay element is in it', () => {
    const overlay = { target: { tagName: 'VARIC-POINTER' } }
    const page = { target: { tagName: 'DIV' } }
    expect(relevantRecord([overlay])).toBe(false)
    expect(relevantRecord([overlay, page])).toBe(true)
    expect(relevantRecord([])).toBe(false)
    expect(relevantRecord([{ target: null }])).toBe(false)
  })
})

describe('the observer wiring', () => {
  interface Observed {
    target: unknown
    options: unknown
  }

  function fakeObserverCtor() {
    const state: {
      callback: ((records: { target: unknown }[]) => void) | null
      observed: Observed[]
      disconnected: number
    } = { callback: null, observed: [], disconnected: 0 }
    const Ctor = function (this: unknown, cb: (records: { target: unknown }[]) => void) {
      state.callback = cb
      return {
        observe: (target: unknown, options: unknown) => state.observed.push({ target, options }),
        disconnect: () => {
          state.disconnected++
        },
      }
    } as unknown as typeof MutationObserver
    return { Ctor, state }
  }

  const doc = { documentElement: { tagName: 'HTML' } } as unknown as Document

  it('watches style attributes only — class flutter is not a capturable edit', () => {
    const { Ctor, state } = fakeObserverCtor()
    observeStyleAttributes({ doc, observer: Ctor }, () => undefined)
    expect(state.observed).toHaveLength(1)
    expect(state.observed[0].options).toEqual({
      attributes: true,
      subtree: true,
      attributeFilter: ['style'],
    })
  })

  it('signals for a page mutation, stays quiet for the overlay`s own', () => {
    const { Ctor, state } = fakeObserverCtor()
    let signals = 0
    observeStyleAttributes({ doc, observer: Ctor }, () => {
      signals++
    })
    state.callback?.([{ target: { tagName: 'VARIC-POINTER' } }])
    expect(signals).toBe(0)
    state.callback?.([{ target: { tagName: 'SECTION' } }])
    expect(signals).toBe(1)
  })

  it('the teardown disconnects', () => {
    const { Ctor, state } = fakeObserverCtor()
    const stop = observeStyleAttributes({ doc, observer: Ctor }, () => undefined)
    stop()
    expect(state.disconnected).toBe(1)
  })
})
