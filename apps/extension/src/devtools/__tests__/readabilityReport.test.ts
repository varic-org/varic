import { describe, expect, it } from 'vitest'
import { fakeDocument } from '../fakeCssom'
import { readabilityOf } from '../readabilityReport'
import { snapshotSheets } from '../sheetSnapshot'

const report = (specs: Parameters<typeof fakeDocument>[0]) => readabilityOf(snapshotSheets(fakeDocument(specs)))

describe('readability accounting', () => {
  it('counts a fully readable page as all', () => {
    const r = report([{ href: 'https://app.example/a.css', rules: [{ selector: '.a' }] }])
    expect(r).toMatchObject({ level: 'all', total: 1, unreadable: 0, readable: 1 })
    expect(r.before).toBe('Baseline taken. All 1 stylesheets on this page are readable.')
  })

  it('counts linear.app-shaped partial blindness and names the host', () => {
    const r = report([
      { href: 'https://static.linear.app/a.css', blocked: true },
      { href: 'https://static.linear.app/b.css', blocked: true },
      { href: 'https://linear.app/c.css', rules: [{ selector: '.a' }] },
    ])
    expect(r).toMatchObject({ level: 'partial', total: 3, unreadable: 2, readable: 1 })
    expect(r.hosts).toEqual(['static.linear.app'])
    expect(r.before).toContain('2 of 3 stylesheets could not be read')
    expect(r.after).toContain('Read 1 of 3 stylesheets')
  })

  it('says the stripe.com case LOUDLY — this is not "nothing changed"', () => {
    // 5/5 unreadable, measured. The diff is structurally incapable of seeing a rule change.
    const r = report([
      { href: 'https://b.stripecdn.com/a.css', blocked: true },
      { href: 'https://b.stripecdn.com/b.css', blocked: true },
    ])
    expect(r.level).toBe('none')
    expect(r.before).toContain('We cannot read any of this page')
    expect(r.before).toContain("element's own style attribute still works")
    expect(r.after).toContain('This is not "nothing changed"')
    expect(r.after).toContain('we were not allowed to look')
  })

  it('lists several blocking hosts readably', () => {
    const r = report([
      { href: 'https://a.cdn/1.css', blocked: true },
      { href: 'https://b.cdn/2.css', blocked: true },
      { href: 'https://c.cdn/3.css', blocked: true },
      { href: 'https://ok/4.css', rules: [] },
    ])
    expect(r.before).toContain('a.cdn, b.cdn and c.cdn')
  })

  it('reports the declaration count, because that is what the cost scales with', () => {
    const r = report([{ rules: [{ selector: '.a', declarations: { gap: '1px', color: 'red' } }] }])
    expect(r.declaration_count).toBe(2)
  })
})
