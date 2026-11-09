import { describe, expect, it } from 'vitest'
import { createDraft, internTarget } from '../packetDraft'
import { reviveDraft, serializeDraft } from '../draftCodec'
import type { TargetCapture } from '../../types/target'

/**
 * THE BUG THIS FILE EXISTS FOR: `JSON.stringify` turns a `Map` into `{}` — silently, with no
 * error. A draft round-tripped without a codec comes back with every target gone while its
 * entries still name them by id, so every mark survives as a row in the list and resolves to
 * nothing. It would look like it worked right up until the build.
 */

function capture(css: string): TargetCapture {
  return {
    selectors: { css, css_stable: css },
    identity: { tag: 'button', attributes: {} },
    text: { own: 'Upgrade', full: 'Upgrade' },
    geometry: { rect: { x: 1, y: 2, w: 30, h: 10 } },
    matched_rules: [],
  } as unknown as TargetCapture
}

function draftWithTargets() {
  const draft = createDraft({
    site: { origin: 'https://app.customer.com', branch: 'main', branch_source: 'default' },
    page: { url: 'https://app.customer.com/pricing', path: '/pricing' },
    environment: {},
  } as never)
  internTarget(draft, capture('button.cta'))
  internTarget(draft, capture('nav a.home'))
  return draft
}

describe('a draft survives the trip to storage and back', () => {
  it('keeps the targets, which a plain JSON round trip would drop', () => {
    const before = draftWithTargets()
    expect(before.targets.size).toBe(2)

    const after = reviveDraft(JSON.parse(JSON.stringify(serializeDraft(before))))

    expect(after).not.toBeNull()
    expect(after?.targets.size).toBe(2)
    expect([...(after?.targets.keys() ?? [])]).toEqual([...before.targets.keys()])
  })

  it('keeps the dedup index, so the same element is not interned twice after a reload', () => {
    const before = draftWithTargets()
    const after = reviveDraft(JSON.parse(JSON.stringify(serializeDraft(before))))!

    const idBefore = [...before.fingerprints.values()][0]
    // Re-picking the SAME element after a navigation must return the id it already had.
    // Without the fingerprint map it would mint a second target for one element, and the
    // packet would describe the same button twice.
    expect(internTarget(after, capture('button.cta'))).toBe(idBefore)
    expect(after.targets.size).toBe(2)
  })

  it('keeps the build id, because it is the idempotency key', () => {
    const before = draftWithTargets()
    const after = reviveDraft(serializeDraft(before))!
    // A build id regenerated on reload would let one designer's marks be accepted twice.
    expect(after.build_id).toBe(before.build_id)
    expect(after.idempotency_key).toBe(before.idempotency_key)
  })

  it('gives back a working clock, not the dead one it was stored without', () => {
    const after = reviveDraft(serializeDraft(draftWithTargets()))!
    expect(typeof after.clock.nextId('t')).toBe('string')
    expect(after.clock.nextId('t')).not.toBe(after.clock.nextId('t'))
  })
})

describe('a stored value that is not a draft', () => {
  it.each([
    ['null', null],
    ['a string', 'nope'],
    ['an empty object', {}],
    ['a future version', { v: 2, build_id: 'x', entries: [], targets: [] }],
    ['no build id', { v: 1, entries: [], targets: [] }],
    ['entries that are not a list', { v: 1, build_id: 'x', entries: 'no', targets: [] }],
  ])('returns null for %s rather than throwing', (_label, value) => {
    // This runs on injection, before the designer has done anything. A throw would leave
    // the page with no draft AND no working capture; a null just starts fresh.
    expect(reviveDraft(value)).toBeNull()
  })
})

describe('a draft that has already been sent', () => {
  it('comes back from storage still sent', () => {
    // The stamp is what stops the next mark riding a build id the server already has. A
    // worker restart between Build and the next mark must not un-spend it.
    const before = draftWithTargets()
    before.sent_at = '2026-08-24T10:05:00.000Z'
    expect(reviveDraft(serializeDraft(before))!.sent_at).toBe('2026-08-24T10:05:00.000Z')
  })

  it('revives a draft stored before the stamp existed as UNSENT, rather than dropping it', () => {
    // Which is what it is. Bumping `v` for an additive field would have thrown away the
    // designer's unsent marks to record something the default already says.
    const stored = { ...serializeDraft(draftWithTargets()) } as Record<string, unknown>
    delete stored.sent_at
    expect(reviveDraft(stored)!.sent_at).toBe('')
  })
})
