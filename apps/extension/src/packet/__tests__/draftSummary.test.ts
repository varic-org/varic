import { describe, expect, it } from 'vitest'
import { addEntry, liveEntries } from '../packetDraft'
import { testDraft } from '../../capture/draftFixture'
import { pagesOf, toRow, toRows } from '../draftSummary'
import type { EntryInit } from '../packetDraft'

function entry(init: Partial<EntryInit> = {}) {
  const draft = testDraft()
  return addEntry(draft, {
    mode: 'pick',
    targets: ['t_1'],
    intent: { kind: 'text', from: 'Get started', to: 'Start free' },
    ...init,
  })
}

describe('a draft entry, as a list row', () => {
  it('reads a text pick as the mock`s Text row', () => {
    const row = toRow(entry())
    expect(row).toMatchObject({ kind: 'Text', glyph: 'T', from: 'Get started', to: 'Start free' })
  })

  it('names the property on a spacing pick, rather than showing two bare numbers', () => {
    const row = toRow(
      entry({ intent: { kind: 'style', property: 'gap', from: '16px', to: '24px', delta: 8 } }),
    )
    expect(row).toMatchObject({ kind: 'Spacing', glyph: '↔', from: 'gap: 16px', to: 'gap: 24px' })
  })

  it('says which side a spacing pick changed, and nothing for all sides', () => {
    const top = { kind: 'style', property: 'margin', side: 'top', from: '80px', to: '60px' }
    const row = toRow(
      entry({ intent: { ...top, declarations: [{ property: 'margin', side: 'top', from: '80px', to: '60px' }] } }),
    )
    expect(row).toMatchObject({ from: 'margin (top side only): 80px', to: 'margin (top side only): 60px' })
    expect(row.details).toEqual(['margin (top side only): 80px → 60px'])
    expect(toRow(entry({ intent: { ...top, side: 'all' } })).from).toBe('margin: 80px')
  })

  it('tags a pick that was widened to every sibling', () => {
    const wide = entry({
      intent: { kind: 'text', from: 'a', to: 'b', scope: { applies_to: 'all', sibling_count: 3 } },
    })
    expect(toRow(wide).scope).toBe('all 3')
    expect(toRow(entry()).scope).toBeNull()
  })

  it('reads a measurement as its own change, with the mark`s label as the reading', () => {
    const row = toRow(
      entry({
        mode: 'measure',
        intent: {
          kind: 'measure',
          marks: [{ kind: 'gap', label: '16 px' }],
          should_be: { property: 'gap', from: '16px', to: '24px' },
        },
      }),
    )
    expect(row).toMatchObject({ kind: 'Distance', glyph: '⇹', from: 'gap: 16px', to: 'gap: 24px', meas: '16 px' })
  })

  it('reads a region as its size, with the instruction on the right', () => {
    const row = toRow(
      entry({
        mode: 'region',
        note: 'this chart needs a legend',
        intent: { kind: 'region', rect: { x: 0, y: 0, w: 320.4, h: 180.7 } },
      }),
    )
    expect(row).toMatchObject({ kind: 'Region', from: 'region · 320×181', to: 'this chart needs a legend' })
    // The instruction is the right-hand side; printing it again as .t3 says it twice.
    expect(row.note).toBe('')
  })

  it('counts the ink on a drawing', () => {
    const row = toRow(
      entry({ mode: 'draw', note: 'align these', intent: { kind: 'draw', marks: [{}, {}] } }),
    )
    expect(row).toMatchObject({ kind: 'Drawing', glyph: '✎', from: 'ink · 2 marks' })
  })

  /** A note is not a change, and a row that calls it one is the lie the toast copy avoids. */
  it('draws a parked note as a Note, whatever mode made it', () => {
    const row = toRow(entry({ intent: { kind: 'text', from: 'a', to: 'b', disposition: 'note' } }))
    expect(row).toMatchObject({ kind: 'Note', glyph: '“', isNote: true })
  })

  /** The intent blob is open BY DESIGN — a new mode must not be a Web Store release. */
  it('renders a mode this build has never heard of rather than a blank row', () => {
    const row = toRow(entry({ mode: 'devtools_capture', intent: { kind: 'invented_later' } }))
    expect(row.kind).toBe('DevTools')
    expect(row.glyph).toBe('{}')
  })

  it('lists only the entries that are still the state', () => {
    const draft = testDraft()
    const first = addEntry(draft, { mode: 'pick', targets: [], intent: { kind: 'text', to: 'one' } })
    addEntry(draft, {
      mode: 'pick',
      targets: [],
      supersedes: first.entry_id,
      intent: { kind: 'text', to: 'two' },
    })
    expect(toRows(liveEntries(draft.entries)).map((r) => r.to)).toEqual(['two'])
  })
})

describe('a DevTools capture row says what actually changed', () => {
  /**
   * Reported from a real session: three separate rule edits, all correctly detected, and all
   * three rendered in the panel as "DevTools / ink · 0 marks". The mode fell through to the
   * ink branch, so the list described every capture as drawing with no marks — identical rows
   * that answer neither "which rule" nor "what moved".
   */
  const capture = (selector: string, declarations: unknown[]) =>
    ({
      entry_id: 'e_1',
      mode: 'devtools_capture',
      note: '',
      intent: { kind: 'style_diff', selector, declarations },
    }) as unknown as Parameters<typeof toRow>[0]

  it('names the rule and the first declaration rather than ink', () => {
    const row = toRow(capture('.plan', [{ property: 'padding-bottom', from: '28px', to: '33px' }]))
    expect(`${row.kind} ${row.from} ${row.to}`).not.toMatch(/ink/)
    // The rule titles the row; the change gets the whole detail line, which at 352px with
    // nowrap+ellipsis is the difference between reading the values and reading "21…".
    expect(row.kind).toBe('.plan')
    expect(row.from).toContain('padding-bottom')
    expect(row.from).toContain('28px')
    expect(row.to).toContain('33px')
  })

  it('counts the rest instead of truncating — one padding edit is four longhands', () => {
    const row = toRow(
      capture('.plan', [
        { property: 'padding-bottom', from: '28px', to: '33px' },
        { property: 'padding-left', from: '22px', to: '27px' },
        { property: 'padding-right', from: '22px', to: '27px' },
        { property: 'padding-top', from: '28px', to: '33px' },
      ]),
    )
    expect(row.to).toContain('+3 more')
  })

  it('says reverted when the capture found nothing left changed', () => {
    const row = toRow(capture('.plan', []))
    expect(row.to).toBe('reverted')
  })

  it('two captures of DIFFERENT rules do not render identically', () => {
    const a = toRow(capture('.plan', [{ property: 'gap', from: '16px', to: '24px' }]))
    const b = toRow(capture('.cta', [{ property: 'color', from: 'red', to: 'blue' }]))
    expect(`${a.kind}${a.from}${a.to}`).not.toBe(`${b.kind}${b.from}${b.to}`)
  })
})

describe('which pages a session covers', () => {
  it('reads each mark`s OWN page, not the one the session began on', () => {
    // Same-origin navigation keeps the draft by design: the designer marks /usage, walks to
    // /demo in the same tab and marks again. Reading the envelope's page here would put both
    // marks on /usage — the defect that `page: { ...draft.currentPage }` closed.
    const draft = testDraft()
    addEntry(draft, { mode: 'pick', targets: ['t_1'], intent: { kind: 'text', from: 'a', to: 'b' } })
    draft.currentPage = { ...draft.page, path: '/demo.html', url: 'https://app.customer.com/demo.html' }
    addEntry(draft, { mode: 'pick', targets: ['t_2'], intent: { kind: 'text', from: 'c', to: 'd' } })
    expect(pagesOf(draft.entries)).toEqual(['/usage', '/demo.html'])
  })

  it('says each page once, in the order it was first marked', () => {
    const draft = testDraft()
    addEntry(draft, { mode: 'pick', targets: ['t_1'], intent: { kind: 'text', from: 'a', to: 'b' } })
    addEntry(draft, { mode: 'pick', targets: ['t_2'], intent: { kind: 'text', from: 'c', to: 'd' } })
    expect(pagesOf(draft.entries)).toEqual(['/usage'])
  })

  it('has nothing to say about a draft with no marks', () => {
    expect(pagesOf([])).toEqual([])
  })
})
