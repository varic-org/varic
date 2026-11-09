import { describe, expect, it } from 'vitest'
import {
  anyPending,
  disclosureLine,
  markLook,
  markReason,
  placedOf,
  renderMarkList,
  shortSha,
  summaryLine,
} from '../sessionMarks'
import type { BuildMarkStatus } from '../../types/messages'

const mark = (over: Partial<BuildMarkStatus> = {}): BuildMarkStatus => ({
  key: 'e1',
  mode: 'pick',
  label: 'increase the card width',
  outcome: 'placed',
  reason: '',
  commit: 'abc1234def5678',
  ...over,
})

describe('what each outcome looks like', () => {
  it('draws the new ledger states', () => {
    expect(markLook('placed')).toBe('placed')
    expect(markLook('pending')).toBe('pending')
    expect(markLook('could_not_place')).toBe('attention')
    expect(markLook('no_outcome')).toBe('attention')
  })

  it('maps the resolver-era outcomes old builds still hold', () => {
    // A finished old build must not read as broken: applied IS placed, and a skip is a
    // could-not-place with its reason.
    expect(markLook('applied')).toBe('placed')
    expect(markLook('applied_flagged')).toBe('placed')
    expect(markLook('skipped')).toBe('attention')
    expect(markLook('asked')).toBe('neutral')
  })

  it('makes no claim about an outcome it does not know', () => {
    // Amber would be a false alarm, green a false promise — a future state gets the dot.
    expect(markLook('some_future_state')).toBe('neutral')
    expect(markLook('')).toBe('neutral')
  })
})

describe('the reason a row shows', () => {
  it('is the server’s own sentence when there is one', () => {
    expect(markReason(mark({ outcome: 'could_not_place', reason: 'text matches nothing' })))
      .toBe('text matches nothing')
    expect(markReason(mark({ outcome: 'skipped', reason: 'band C' }))).toBe('band C')
  })

  it('never renders "no outcome reported" as a blank', () => {
    // That state IS a surfaced bug (EVIDENCE_THROUGH_PLAN §4); a blank would bury it again.
    expect(markReason(mark({ outcome: 'no_outcome', reason: '' }))).toBe('no outcome reported')
    expect(markReason(mark({ outcome: 'placed', reason: '' }))).toBe('')
  })
})

describe('the summary the row leads with', () => {
  it('counts placed over total', () => {
    const marks = [
      mark(),
      mark({ key: 'e2', outcome: 'could_not_place' }),
      mark({ key: 'e3', outcome: 'pending' }),
      mark({ key: 'e4', outcome: 'no_outcome' }),
    ]
    expect(summaryLine(marks)).toBe('1 of 4 changed')
  })

  it('counts the historical applied states as changed', () => {
    expect(summaryLine([mark({ outcome: 'applied' }), mark({ outcome: 'applied_flagged' }), mark({ outcome: 'asked' })]))
      .toBe('2 of 3 changed')
  })

  it('says 0 of M out loud — a done build that placed nothing is not a success', () => {
    expect(summaryLine([mark({ outcome: 'could_not_place' }), mark({ outcome: 'skipped' })]))
      .toBe('0 of 2 changed')
  })

  it('counts placed marks, resolver-era applied included', () => {
    expect(placedOf([mark(), mark({ outcome: 'applied' }), mark({ outcome: 'pending' })])).toBe(2)
    expect(placedOf([])).toBe(0)
  })
})

describe('whether the build is still working through the marks', () => {
  it('is pending while any single mark is', () => {
    expect(anyPending([mark(), mark({ outcome: 'pending' })])).toBe(true)
    expect(anyPending([mark(), mark({ outcome: 'could_not_place' })])).toBe(false)
    expect(anyPending([])).toBe(false)
  })
})

describe('the closed accordion’s one line', () => {
  it('is the verdict once every mark has settled', () => {
    expect(disclosureLine([mark(), mark({ outcome: 'skipped' })])).toBe('1 of 2 changed — see each mark')
  })

  it('is just the count while any mark is pending — "0 of 5 changed" over pending marks is a verdict nobody reached', () => {
    const pending = [mark({ outcome: 'pending' }), mark({ key: 'e2', outcome: 'pending' })]
    expect(disclosureLine(pending)).toBe('2 marks — see each')
    expect(disclosureLine([mark({ outcome: 'pending' })])).toBe('1 mark — see each')
  })
})

describe('drawing the ledger', () => {
  it('renders nothing for an empty ledger', () => {
    expect(renderMarkList([])).toBe('')
  })

  it('leads with the disclosure line, then one line per mark, outcome glyph first', () => {
    const html = renderMarkList([mark(), mark({ key: 'e2', outcome: 'could_not_place', reason: 'two candidates', commit: '' })])
    expect(html).toContain('1 of 2 changed — see each mark')
    expect(html).toContain('mk-g ok')
    expect(html).toContain('mk-g warn')
    expect(html).toContain('increase the card width')
    expect(html).toContain('two candidates')
  })

  it('is an accordion, DEFAULT CLOSED — a real button, so the keyboard reaches it', () => {
    const html = renderMarkList([mark()])
    expect(html).toContain('<button class="marksum" data-ledger aria-expanded="false">')
    expect(html).toContain('<ul class="marks" hidden>')
  })

  it('opens when the caller says this row is open', () => {
    const html = renderMarkList([mark()], true)
    expect(html).toContain('aria-expanded="true"')
    expect(html).toContain('<ul class="marks">')
    expect(html).not.toContain('hidden')
  })

  it('shortens the commit to the 7 chars the PR uses, and drops the code tag without one', () => {
    expect(shortSha('abc1234def5678')).toBe('abc1234')
    const html = renderMarkList([mark()])
    expect(html).toContain('<code class="mk-sha">abc1234</code>')
    expect(renderMarkList([mark({ commit: '' })])).not.toContain('mk-sha')
  })

  it('truncates a long reason and keeps the whole sentence on the title', () => {
    const long = 'x'.repeat(120)
    const html = renderMarkList([mark({ outcome: 'could_not_place', reason: long })])
    expect(html).toContain(`title="${long}"`)
    expect(html).toContain('x'.repeat(89) + '…')
    expect(html).not.toContain('x'.repeat(120) + '<')
  })

  it('escapes what came off the wire — labels and reasons are the customer’s text', () => {
    const html = renderMarkList([
      mark({ label: '<img onerror=x>', outcome: 'could_not_place', reason: '"quoted" & <b>' }),
    ])
    expect(html).not.toContain('<img')
    expect(html).toContain('&lt;img onerror=x&gt;')
    expect(html).toContain('&quot;quoted&quot; &amp; &lt;b&gt;')
  })

  it('never draws a nameless row — mode, then key, stand in for a missing label', () => {
    expect(renderMarkList([mark({ label: '', mode: 'draw' })])).toContain('>draw<')
    expect(renderMarkList([mark({ label: '', mode: '', key: 'e7' })])).toContain('>e7<')
  })
})
