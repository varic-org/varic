import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { absentImage } from '../bitmapSource'
import { addPickEntry, isNoOp } from '../pickEntry'
import { activeEntries, createDraft, toPacket } from '../../packet/packetDraft'
import { clearShelf, shelveCrop } from '../cropAsset'
import type { DraftClock } from '../../packet/packetDraft'
import type { PickSubmission } from '../pickEntry'
import type { TargetCapture } from '../../types/target'

// `shelveCrop` UPLOADS now (upload-first), so it needs the worker hop stubbed — the same
// boundary the real code uses. Without it the upload fails and the crop is honestly
// reported as absent, which is a different test than this one.
beforeEach(() => {
  ;(globalThis as unknown as { chrome: unknown }).chrome = {
    runtime: {
      sendMessage: (msg: Record<string, unknown>) =>
        Promise.resolve(
          msg.kind === 'create-asset' ? { ok: true, asset_id: 'as_server1', bytes: 1 } : { kept: true },
        ),
    },
  }
})

afterEach(() => {
  delete (globalThis as unknown as { chrome?: unknown }).chrome
})

function draft() {
  let n = 0
  const clock: DraftClock = {
    now: () => '2026-08-21T09:00:00.000Z',
    nextId: (prefix) => `${prefix}_${++n}`,
  }
  return createDraft({
    clock,
    site: { origin: 'https://app.customer.com', branch: 'main', branch_source: 'default' },
    page: { url: 'https://app.customer.com/pricing', path: '/pricing', query: {}, title: 'Pricing', referrer: '', lang: 'en' },
    environment: {
      viewport: { w: 1440, h: 900 },
      dpr: 2,
      zoom: 1,
      units: 'css-px',
      color_scheme: 'light',
      prefers_reduced_motion: false,
      user_agent: 'test',
      captured_at: '2026-08-21T09:00:00.000Z',
    },
  })
}

function capture(over: Partial<TargetCapture> = {}): TargetCapture {
  return {
    selectors: { css: 'section.plans > div.plan:nth-of-type(2)', css_stable: '[data-testid="plan"]' },
    identity: { tag: 'div', id: '', classes: ['plan'], attributes: { 'data-testid': 'plan' } },
    text: { own: 'Get started', full: 'Get started', normalized: 'get started', truncated: false },
    geometry: { rect: { x: 10, y: 20, w: 320, h: 412 }, scroll: { x: 0, y: 0 }, in_viewport: true },
    computed: { gap: '16px' },
    matched_rules: [],
    ancestors: [],
    siblings: { index: 1, count: 3, same_shape: true },
    ...over,
  }
}

function submission(over: Partial<PickSubmission> = {}): PickSubmission {
  return {
    capture: capture(),
    change: { kind: 'text', from: 'Get started', to: 'Start free' },
    scope: { scope: 'all', count: 3, index: 1, asked: true },
    caps: { text_truncated_count: 0, matched_rules_truncated_count: 0 },
    ...over,
  }
}

describe('addPickEntry', () => {
  it("sends mode 'pick' — the wire vocabulary the backend already knows", () => {
    const d = draft()
    expect(addPickEntry(d, submission()).mode).toBe('pick')
  })

  it('interns the element and references it by id, never inline', () => {
    const d = draft()
    const entry = addPickEntry(d, submission())
    expect(entry.targets).toHaveLength(1)
    const packet = toPacket(d)
    expect(Object.keys(packet.targets)).toEqual(entry.targets)
    expect(packet.entries[0].targets[0]).toBe(entry.targets[0])
  })

  it('an element picked twice is ONE target with two entries', () => {
    const d = draft()
    const first = addPickEntry(d, submission())
    const second = addPickEntry(d, submission({ change: { kind: 'style', property: 'gap', from: '16px', to: '24px', delta: 8 } }))
    expect(second.targets).toEqual(first.targets)
    expect(Object.keys(toPacket(d).targets)).toHaveLength(1)
    expect(toPacket(d).entries).toHaveLength(2)
  })

  it('two different elements are two targets', () => {
    const d = draft()
    addPickEntry(d, submission())
    addPickEntry(d, submission({ capture: capture({ selectors: { css: 'h1', css_stable: '#title' } }) }))
    expect(Object.keys(toPacket(d).targets)).toHaveLength(2)
  })

  it('records the scope answer AND whether the question was ever asked', () => {
    const d = draft()
    const asked = addPickEntry(d, submission())
    expect(asked.intent.scope).toEqual({
      applies_to: 'all',
      sibling_count: 3,
      sibling_index: 1,
      asked_at_pick_time: true,
    })
    // The distinction no agent can recover later: never asked is not the same fact as
    // "the designer chose just this one".
    const unasked = addPickEntry(
      d,
      submission({ scope: { scope: 'one', count: 1, index: 0, asked: false } }),
    )
    expect(unasked.intent.scope).toMatchObject({ applies_to: 'one', asked_at_pick_time: false })
  })

  it('labels its units, because the choice of unit is what OQ-4 left open', () => {
    const d = draft()
    expect(addPickEntry(d, submission()).intent.units).toBe('css-px')
  })

  it('carries every truncation count into the open intent payload', () => {
    const d = draft()
    const entry = addPickEntry(
      d,
      submission({ caps: { text_truncated_count: 812, matched_rules_truncated_count: 4 } }),
    )
    expect(entry.intent.caps).toEqual({
      text_truncated_count: 812,
      matched_rules_truncated_count: 4,
      // No crop landed by submit time — stated, never implied by a missing key.
      image_available: false,
    })
  })

  it('an edited mark supersedes the one it replaces, and only the new one is state', () => {
    const d = draft()
    const first = addPickEntry(d, submission())
    const second = addPickEntry(d, submission({ supersedes: first.entry_id }))
    const packet = toPacket(d)
    // Envelope 2: only the live one is in `entries`; the replaced one is provenance.
    expect(packet.entries).toHaveLength(1)
    expect(packet.entries[0].entry_id).toBe(second.entry_id)
    expect(packet.superseded.map((e) => e.entry_id)).toEqual([first.entry_id])
    expect(activeEntries(packet)).toEqual([packet.entries[0]])
    expect(second.supersedes).toBe(first.entry_id)
  })

  it('carries the page-wide duplicate scan, including an honest zero', () => {
    const d = draft()
    const dup = {
      count: 2,
      truncated: false,
      scan_incomplete: false,
      others: [{ selector: 'footer > span', where: 'footer > span, below the viewport', text: 'Acme' }],
    }
    expect(addPickEntry(d, submission({ duplicates: dup })).intent.duplicates).toEqual(dup)
    // Zero duplicates is a REAL answer the agent can lean on — present, never absent.
    const zero = { count: 0, truncated: false, scan_incomplete: false, others: [] }
    expect(addPickEntry(d, submission({ duplicates: zero })).intent.duplicates).toEqual(zero)
  })

  it('keeps the designer note as the agent tiebreaker', () => {
    const d = draft()
    expect(addPickEntry(d, submission({ note: 'use the token, not a literal' })).note).toBe(
      'use the token, not a literal',
    )
  })
})

describe('the pick crop on the entry', () => {
  beforeEach(() => clearShelf())

  const cropBytes = () => ({
    bytes: new Uint8Array(48_000).fill(7),
    media_type: 'image/webp',
    w: 640,
    h: 400,
    attempts: 1,
  })

  it('wakes the dormant crop_asset_id and puts the AssetRef on the packet', async () => {
    const d = draft()
    const image = await shelveCrop(cropBytes())
    const entry = addPickEntry(d, submission({ image }))
    const packet = toPacket(d)
    expect(packet.targets[entry.targets[0]].crop_asset_id).toBe(image.asset_id)
    expect(d.assets).toHaveLength(1)
    expect(d.assets[0].asset_id).toBe(image.asset_id)
    expect(entry.intent.caps).toMatchObject({ image_available: true })
    // No delivery status to ride along any more: the pixels were stored before this id
    // existed, so an id on the packet is proof rather than a promise.
    expect('delivery' in (entry.intent.image as object)).toBe(false)
  })

  it('a submit that beat the encoder ships without a crop and says so', () => {
    const d = draft()
    const entry = addPickEntry(d, submission())
    expect(entry.intent.caps).toMatchObject({ image_available: false })
    expect('image' in entry.intent).toBe(false)
    expect('crop_asset_id' in toPacket(d).targets[entry.targets[0]]).toBe(false)
    expect(d.assets).toHaveLength(0)
  })

  it('a crop that FAILED states its reason and sets no asset id', () => {
    const d = draft()
    const entry = addPickEntry(d, submission({ image: absentImage('the tab navigated away') }))
    expect(entry.intent.caps).toMatchObject({ image_available: false })
    expect(entry.intent.image).toEqual({ available: false, reason: 'the tab navigated away' })
    expect('crop_asset_id' in toPacket(d).targets[entry.targets[0]]).toBe(false)
    expect(d.assets).toHaveLength(0)
  })

  it('never puts image BYTES in the entry — the packet is capped at 1 MiB', async () => {
    const d = draft()
    const image = await shelveCrop(cropBytes())
    const entry = addPickEntry(d, submission({ image }))
    expect(JSON.stringify(entry.intent)).not.toContain('data:')
    expect(JSON.stringify(entry.intent).length).toBeLessThan(1500)
  })
})

describe('isNoOp', () => {
  it('refuses a text change that changed nothing', () => {
    expect(isNoOp({ kind: 'text', from: 'Buy', to: 'Buy' })).toBe(true)
    expect(isNoOp({ kind: 'text', from: 'Buy', to: '   ' })).toBe(true)
    expect(isNoOp({ kind: 'text', from: 'Buy', to: 'Try free' })).toBe(false)
  })

  it('refuses a style change with a zero delta', () => {
    expect(isNoOp({ kind: 'style', property: 'gap', from: '16px', to: '16px', delta: 0 })).toBe(true)
    expect(isNoOp({ kind: 'style', property: 'gap', from: '16px', to: '24px', delta: 8 })).toBe(false)
  })
})
