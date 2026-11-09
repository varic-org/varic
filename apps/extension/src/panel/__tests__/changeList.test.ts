import { describe, expect, it } from 'vitest'
import { EMPTY_HTML, renderChangeList, renderRow } from '../changeList'
import type { ChangeRow } from '../../packet/draftSummary'

function row(over: Partial<ChangeRow> = {}): ChangeRow {
  return {
    entry_id: 'e_1',
    glyph: 'T',
    kind: 'Text',
    from: 'Get started',
    to: 'Start free',
    note: '',
    scope: null,
    meas: null,
    isNote: false,
    assetId: null,
    details: [],
    ...over,
  }
}

describe('the change list', () => {
  it('draws the mock`s empty state when there is nothing picked', () => {
    const html = renderChangeList([], 'app.fernway.io/pricing')
    expect(html).toBe(EMPTY_HTML)
    expect(html).toContain('class="empty"')
    expect(html).toContain('class="big"')
    expect(html).toContain('Nothing picked yet.')
    expect(html).toContain('Click anything on the page.')
  })

  it('draws one .item per entry, under the route label', () => {
    const html = renderChangeList([row(), row({ entry_id: 'e_2' })], 'app.fernway.io/pricing')
    expect(html.match(/class="item"/g)).toHaveLength(2)
    expect(html).toContain('<p class="secl">app.fernway.io/pricing</p>')
    expect(html).not.toContain('class="empty"')
  })

  it('puts the pink arrow between the two sides, in .t2', () => {
    expect(renderRow(row())).toContain(
      '<div class="t2">Get started <span class="arrow">&rarr;</span> Start free</div>',
    )
  })

  it('gives every row a delete button carrying its entry id', () => {
    expect(renderRow(row({ entry_id: 'e_7' }))).toContain(
      '<button class="del" data-entry="e_7" aria-label="Remove">&times;</button>',
    )
  })

  it('renders the scope and measurement tags only when there is one', () => {
    expect(renderRow(row())).not.toContain('scopetag')
    expect(renderRow(row({ scope: 'all 3' }))).toContain('<span class="scopetag">all 3</span>')
    expect(renderRow(row({ meas: '24 px' }))).toContain('<span class="meastag">24 px</span>')
  })

  it('marks a note as a note, since the resolver reads it differently', () => {
    expect(renderRow(row({ isNote: true }))).toContain('<span class="st-pill st-note">note</span>')
  })

  it('quotes the designer`s own words in .t3, and omits the line when there are none', () => {
    expect(renderRow(row({ note: 'too tight' }))).toContain('<div class="t3">&ldquo;too tight&rdquo;</div>')
    expect(renderRow(row())).not.toContain('t3')
  })

  /**
   * The strings in a row came out of the CUSTOMER'S page — a class name, a `data-testid`,
   * whatever the site's author typed. The panel runs on the extension's own origin with
   * chrome.* in scope, so an injection here is worth something to an attacker.
   */
  it('escapes everything, because every string came from the page', () => {
    const html = renderRow(
      row({ from: '<img src=x onerror=alert(1)>', to: '"&\'', entry_id: '"><script>' }),
    )
    expect(html).not.toContain('<img')
    expect(html).not.toContain('<script')
    expect(html).toContain('&lt;img')
  })

  it('truncates a long side rather than letting the row wrap', () => {
    const html = renderRow(row({ from: 'x'.repeat(80) }))
    expect(html).toContain('…')
    expect(html).not.toContain('x'.repeat(40))
  })
})

describe('the screenshot on a row', () => {
  it('renders a real picture button when the mark has a crop', () => {
    const html = renderRow(row({ assetId: 'as_7' }))
    expect(html).toContain('button class="thumb shot"')
    expect(html).toContain('data-shot="as_7"')
    // src is deliberately EMPTY here: the bytes are not in the row, and an <img> with a src
    // the renderer cannot resolve flashes a broken-image icon over the designer's work.
    expect(html).toContain('<img alt="" />')
  })

  it('falls back to the glyph when the mark has no crop', () => {
    const html = renderRow(row({ assetId: null }))
    expect(html).not.toContain('button class="thumb shot"')
    expect(html).toContain('<div class="thumb">')
  })

  it('falls back to the glyph when the row predates the field entirely', () => {
    // The panel and the content script are separately loaded bundles: a designer can be on
    // a page injected before the extension updated, whose rows have no assetId at all.
    const { assetId: _dropped, details: _also, ...older } = row({ assetId: null })
    const html = renderRow(older as never)
    expect(html).toContain('<div class="thumb">')
  })
})

describe('a mark that changes several properties', () => {
  it('lists every declaration in the drawer, not just the first', () => {
    const html = renderRow(row({ details: ['padding: 16px → 24px', 'margin: 0px → 12px'] }))
    expect(html).toContain('padding: 16px → 24px')
    expect(html).toContain('margin: 0px → 12px')
  })

  it('offers a chevron when there is something to expand', () => {
    const html = renderRow(row({ details: ['padding: 16px → 24px'] }))
    expect(html).toContain('button class="disc"')
    expect(html).toContain('data-disc="e_1"')
  })

  it('offers no chevron when the mark has nothing under it', () => {
    // A control that opens an empty drawer teaches the designer not to press it.
    expect(renderRow(row({ details: [], assetId: null }))).not.toContain('button class="disc"')
  })

  it('keys the drawer by the MARK, so a mark with no picture still has one', () => {
    const html = renderRow(row({ details: ['gap: 8px → 12px'], assetId: null }))
    expect(html).toContain('data-panel="e_1"')
    expect(html).not.toContain('button class="thumb shot"')
  })

  it('escapes a declaration, because the property name came from the page', () => {
    const html = renderRow(row({ details: ['<img src=x onerror=1>: 1px'] }))
    expect(html).not.toContain('<img src=x')
    expect(html).toContain('&lt;img')
  })
})
