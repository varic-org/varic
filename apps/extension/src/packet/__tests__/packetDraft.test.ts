import { describe, expect, it } from 'vitest'
import {
  activeEntries,
  addEntry,
  clearEntries,
  createDraft,
  fingerprint,
  internTarget,
  isSpent,
  removeEntry,
  toPacket,
} from '../packetDraft'
import { testDraft } from '../../capture/draftFixture'
import type { DraftClock } from '../packetDraft'
import type { TargetCapture } from '../../types/target'

function fakeClock(): DraftClock {
  let n = 0
  return {
    now: () => `2026-08-21T09:00:0${n % 10}.000Z`,
    nextId: (prefix) => `${prefix}_${++n}`,
  }
}

function draft() {
  return createDraft({
    clock: fakeClock(),
    site: { origin: 'https://app.customer.com', branch: 'main', branch_source: 'default' },
    page: {
      url: 'https://app.customer.com/settings/billing?tab=plan',
      path: '/settings/billing',
      query: { tab: 'plan' },
      title: 'Billing',
      referrer: '',
      lang: 'en-US',
    },
    environment: {
      viewport: { w: 1440, h: 900 },
      dpr: 2,
      zoom: 1,
      units: 'css-px',
      color_scheme: 'dark',
      prefers_reduced_motion: false,
      user_agent: 'test',
      captured_at: '2026-08-21T09:00:00.000Z',
    },
  })
}

function capture(over: Partial<TargetCapture> = {}): TargetCapture {
  return {
    selectors: { css: 'main > div.plan-card:nth-child(3)' },
    identity: { tag: 'div', id: '', classes: ['plan-card'], attributes: {} },
    text: { own: 'Team', full: 'Team', normalized: 'team', truncated: false },
    geometry: {
      rect: { x: 712, y: 344, w: 320, h: 412 },
      scroll: { x: 0, y: 1180 },
      in_viewport: true,
    },
    computed: { padding: '28px 22px' },
    matched_rules: [],
    ancestors: [],
    siblings: { index: 2, count: 3, same_shape: true },
    ...over,
  }
}

describe('envelope', () => {
  it('carries both version numbers, distinctly', () => {
    const p = toPacket(draft())
    expect(p.v).toBe(1)
    expect(p.schema.envelope).toBe(2)
    expect(typeof p.schema.client).toBe('string')
    // A string build id must never be read as the behavior version.
    expect(p.schema.client).not.toBe(p.schema.envelope)
  })

  it('labels the unit alongside dpr and zoom (OQ-4)', () => {
    const p = toPacket(draft())
    expect(p.environment.units).toBe('css-px')
    expect(p.environment.dpr).toBe(2)
    expect(p.environment.zoom).toBe(1)
  })

  it('declares capabilities even though nothing reads them yet', () => {
    expect(toPacket(draft()).capabilities).toContain('region')
  })

  it('has no priority/severity/effort fields on an entry', () => {
    const d = draft()
    const entry = addEntry(d, { mode: 'pick', intent: { kind: 'text' }, targets: [] })
    for (const banned of ['priority', 'severity', 'effort']) {
      expect(Object.keys(entry)).not.toContain(banned)
    }
  })
})

describe('idempotency_key', () => {
  it('is minted once and survives every retry of the same build', () => {
    const d = draft()
    const first = toPacket(d)
    addEntry(d, { mode: 'pick', intent: { kind: 'text' }, targets: [] })
    const afterMoreWork = toPacket(d)
    const retry = toPacket(d)
    expect(afterMoreWork.idempotency_key).toBe(first.idempotency_key)
    expect(retry.idempotency_key).toBe(first.idempotency_key)
    expect(retry.build_id).toBe(first.build_id)
  })

  it('differs between two separate builds', () => {
    // The real clock, not the fake one — two fakes would each restart at 1 and prove nothing.
    const init = {
      site: draft().site,
      page: draft().page,
      environment: draft().environment,
    }
    expect(toPacket(createDraft(init)).idempotency_key).not.toBe(
      toPacket(createDraft(init)).idempotency_key,
    )
  })
})

describe('target map', () => {
  it('gives one id to an element referenced by two entries', () => {
    const d = draft()
    const a = internTarget(d, capture())
    const b = internTarget(d, capture())
    expect(b).toBe(a)
    const p = toPacket(d)
    expect(Object.keys(p.targets)).toEqual([a])
    expect(p.targets[a]!.target_id).toBe(a)
  })

  it('dedupes on css_stable across differing computed css paths', () => {
    const d = draft()
    const a = internTarget(
      d,
      capture({ selectors: { css: 'div:nth-child(3)', css_stable: '[data-testid="plan"]' } }),
    )
    const b = internTarget(
      d,
      capture({ selectors: { css: 'main div:nth-child(3)', css_stable: '[data-testid="plan"]' } }),
    )
    expect(b).toBe(a)
    expect(Object.keys(toPacket(d).targets)).toHaveLength(1)
  })

  it('keeps distinct elements distinct', () => {
    const d = draft()
    const a = internTarget(d, capture())
    const b = internTarget(d, capture({ selectors: { css: 'main > div.plan-card:nth-child(4)' } }))
    expect(b).not.toBe(a)
    expect(Object.keys(toPacket(d).targets)).toHaveLength(2)
  })

  it('keeps two siblings that share a selector as two targets', () => {
    const d = draft()
    const css = 'ul.cards > li.card'
    const second = internTarget(d, capture({ selectors: { css, xpath: '/ul[1]/li[2]' } }))
    const third = internTarget(d, capture({ selectors: { css, xpath: '/ul[1]/li[3]' } }))
    expect(third).not.toBe(second)
    expect(internTarget(d, capture({ selectors: { css, xpath: '/ul[1]/li[3]' } }))).toBe(third)
  })

  it('fills fields the first capture lacked without overwriting what it saw', () => {
    const d = draft()
    const id = internTarget(d, capture({ computed: { padding: '28px 22px' } }))
    internTarget(
      d,
      capture({
        computed: { padding: 'WRONG' },
        crop_asset_id: 'a_crop_1',
        matched_rules: [
          {
            sheet: 'https://app.customer.com/a.css',
            readable: true,
            selector: '.plan-card',
            specificity: [0, 1, 0],
            declarations: { padding: '28px 22px' },
          },
        ],
      }),
    )
    const t = toPacket(d).targets[id]!
    expect(t.computed.padding).toBe('28px 22px')
    expect(t.crop_asset_id).toBe('a_crop_1')
    expect(t.matched_rules).toHaveLength(1)
  })

  it('records an unreadable cross-origin sheet distinguishably from no match', () => {
    const d = draft()
    const id = internTarget(
      d,
      capture({
        matched_rules: [
          { sheet: 'https://cdn.thirdparty.com/w.css', readable: false, reason: 'cross_origin' },
        ],
      }),
    )
    const rules = toPacket(d).targets[id]!.matched_rules
    expect(rules).toHaveLength(1)
    expect(rules[0]!.readable).toBe(false)
  })

  it('refuses to fingerprint an element with no selector at all', () => {
    expect(fingerprint(capture({ selectors: { css: '' } }))).toBe(null)
  })

  it('entries reference targets by id, never by inline object', () => {
    const d = draft()
    const id = internTarget(d, capture())
    const entry = addEntry(d, { mode: 'pick', intent: { kind: 'text' }, targets: [id] })
    expect(entry.targets).toEqual([id])
    expect(JSON.stringify(entry)).not.toContain('matched_rules')
  })
})

describe('supersede semantics', () => {
  it('moves the replaced entry OUT of entries and keeps it as provenance', () => {
    const d = draft()
    const first = addEntry(d, { mode: 'pick', intent: { kind: 'style' }, targets: [] })
    const second = addEntry(d, {
      mode: 'devtools_capture',
      intent: { kind: 'css_diff' },
      targets: [],
      supersedes: first.entry_id,
    })
    const p = toPacket(d)
    // ENVELOPE 2: `entries` is the live set BY CONSTRUCTION. It used to hold both and
    // every reader had to filter — seven of them server-side, and the one that forgot
    // would silently act on a retired mark.
    expect(p.entries.map((e) => e.entry_id)).toEqual([second.entry_id])
    // Not discarded: provenance, and the answer to "why did they re-capture?".
    expect(p.superseded.map((e) => e.entry_id)).toEqual([first.entry_id])
    // The rule still holds when applied — it just has nothing left to remove.
    expect(activeEntries(p).map((e) => e.entry_id)).toEqual([second.entry_id])
  })

  it('collapses a chain to its last link', () => {
    const d = draft()
    const e1 = addEntry(d, { mode: 'pick', intent: { kind: 'style' }, targets: [] })
    const e2 = addEntry(d, {
      mode: 'pick',
      intent: { kind: 'style' },
      targets: [],
      supersedes: e1.entry_id,
    })
    const e3 = addEntry(d, {
      mode: 'pick',
      intent: { kind: 'style' },
      targets: [],
      supersedes: e2.entry_id,
    })
    expect(activeEntries(toPacket(d)).map((e) => e.entry_id)).toEqual([e3.entry_id])
  })

  it('applies to every mode, not just devtools_capture', () => {
    const d = draft()
    const e1 = addEntry(d, { mode: 'region', intent: { kind: 'region' }, targets: [] })
    addEntry(d, {
      mode: 'region',
      intent: { kind: 'region' },
      targets: [],
      supersedes: e1.entry_id,
    })
    expect(activeEntries(toPacket(d))).toHaveLength(1)
  })

  it('leaves supersedes absent rather than empty when nothing is replaced', () => {
    const d = draft()
    const e = addEntry(d, { mode: 'pick', intent: { kind: 'text' }, targets: [] })
    expect('supersedes' in e).toBe(false)
  })
})

describe('the panel edits the draft', () => {
  it('removes one entry by id, leaving the rest', () => {
    const d = testDraft()
    const a = addEntry(d, { mode: 'pick', targets: [], intent: { kind: 'text' } })
    const b = addEntry(d, { mode: 'pick', targets: [], intent: { kind: 'text' } })
    expect(removeEntry(d, a.entry_id)).toBe(true)
    expect(d.entries.map((e) => e.entry_id)).toEqual([b.entry_id])
  })

  /**
   * A REMOVAL, not a supersede. `supersedes` records that a mark was replaced by a better one
   * and is provenance the resolver reads; a mark the designer deleted before ever pressing
   * Build was never evidence of anything, and carrying it as history would put a suggestion
   * in the PR that the designer explicitly withdrew.
   */
  it('leaves no trace of a removed entry in the packet', () => {
    const d = testDraft()
    const a = addEntry(d, { mode: 'pick', targets: [], intent: { kind: 'text', to: 'gone' } })
    removeEntry(d, a.entry_id)
    expect(JSON.stringify(toPacket(d))).not.toContain('gone')
  })

  it('says so when the id is not there, rather than silently doing nothing', () => {
    expect(removeEntry(testDraft(), 'e_nope')).toBe(false)
  })

  it('clears every entry, and a cleared draft submits nothing', () => {
    const d = testDraft()
    addEntry(d, { mode: 'pick', targets: [], intent: { kind: 'text' } })
    clearEntries(d)
    expect(toPacket(d).entries).toEqual([])
  })

  // `toPacket` ships `draft.assets` verbatim, so an AssetRef left behind by "Clear all
  // changes" is still DECLARED: the uploader sends its pixels, and it counts against the
  // per-build image cap, for a mark the designer explicitly threw away.
  it('clears the declared assets too — a withdrawn mark uploads no screenshot', () => {
    const d = testDraft()
    d.assets.push({
      asset_id: 'as_1',
      role: 'crop',
      media_type: 'image/webp',
      w: 10,
      h: 10,
      bytes: 100,
      sha256: 'x',
    })
    clearEntries(d)
    expect(toPacket(d).assets).toEqual([])
  })
})

describe('a mark records the page it was made on', () => {
  // One build spans one ORIGIN but may span several PAGES of it: the designer marks up
  // /settings/billing, walks to /pricing in the same tab and marks again. The route is what
  // tells the resolver which instance of a shared component was meant, so a mark that
  // inherits the page the SESSION began on is a confident edit to the wrong screen.
  const pricing = {
    url: 'https://app.customer.com/pricing',
    path: '/pricing',
    query: {},
    title: 'Pricing',
    referrer: '',
    lang: 'en-US',
  }

  function mark(d: ReturnType<typeof draft>) {
    return addEntry(d, { mode: 'pick', targets: [], intent: { kind: 'text' } })
  }

  it('stamps the page the draft started on when nothing moved', () => {
    const d = draft()
    expect(mark(d).page?.path).toBe('/settings/billing')
  })

  it('stamps the NEW page after the designer navigates', () => {
    const d = draft()
    const first = mark(d)
    d.currentPage = pricing
    const second = mark(d)

    expect(first.page?.path).toBe('/settings/billing')
    expect(second.page?.path).toBe('/pricing')
  })

  it('does not rewrite marks already recorded', () => {
    // The failure a shared reference would cause: `currentPage` is mutated in place, so
    // storing it by reference would silently move every earlier mark to the latest page.
    const d = draft()
    const first = mark(d)
    d.currentPage = pricing
    mark(d)

    expect(first.page?.url).toBe('https://app.customer.com/settings/billing?tab=plan')
  })

  it('carries the page onto the wire packet', () => {
    const d = draft()
    mark(d)
    d.currentPage = pricing
    mark(d)

    const paths = toPacket(d).entries.map((e) => e.page?.path)
    expect(paths).toEqual(['/settings/billing', '/pricing'])
    // The envelope still describes where the session began — it is the fallback for a
    // client that does not stamp entries, not the answer for these.
    expect(toPacket(d).page.path).toBe('/settings/billing')
  })
})

/**
 * THE RULE BOTH RENEW PATHS SHARE. `markingOn()` (the next mark's funnel, §7) and the
 * panel's "Mark up this page" over a sent session (`draft-renew`) both decide "keep this
 * draft or open a fresh one" through `isSpent` — the two paths drifting apart is how one of
 * them starts feeding marks into a spent idempotency key, where the server dedups them away
 * silently.
 */
describe('a sent draft is spent', () => {
  it('a draft that was never sent is NOT spent — renewing must never discard live work', () => {
    const d = draft()
    expect(isSpent(d)).toBe(false)
  })

  it('a sent draft is spent the moment sent_at lands', () => {
    const d = draft()
    d.sent_at = '2026-08-28T10:00:00.000Z'
    expect(isSpent(d)).toBe(true)
  })

  it('no draft at all is not spent — there is nothing to renew, and nothing to mint yet', () => {
    expect(isSpent(null)).toBe(false)
  })
})
