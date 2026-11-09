import { describe, expect, it } from 'vitest'
import manifest from '../../../manifest.json'
import { CAPABILITIES } from '../../packet/packetDraft'
import {
  BITMAP_PERMISSION,
  BITMAP_PERMISSIONS,
  absentImage,
  bitmapAvailability,
  capturedImage,
} from '../bitmapSource'

/**
 * The seam and the manifest must agree, and this is the thing that keeps them agreeing.
 *
 * It fails in BOTH directions, and it did its job once already in each. While the manifest
 * requested no bitmap permission, flipping the seam to `available: true` failed here — the
 * packet would have claimed an image it could not take. Now that the permission is bought,
 * removing it while the loupe and the crops still call `captureVisibleTab` fails here too.
 */
describe('the bitmap seam agrees with the manifest', () => {
  const granted = (manifest.permissions as string[]).filter((p) => BITMAP_PERMISSIONS.includes(p))

  it('reports availability from what the manifest actually grants', () => {
    expect(bitmapAvailability().available).toBe(granted.length > 0)
  })

  it('this build HAS a bitmap permission, so the loupe and crops are real', () => {
    expect(granted).toEqual([BITMAP_PERMISSION])
    expect(bitmapAvailability().available).toBe(true)
  })

  it('bought the narrow one — activeTab is a gesture grant, tabs is standing access', () => {
    expect(BITMAP_PERMISSION).toBe('activeTab')
    expect(granted).not.toContain('tabs')
  })
})

describe('the declared capabilities match the seam', () => {
  it("advertises 'crops' exactly when a bitmap can be taken", () => {
    expect(CAPABILITIES.includes('crops')).toBe(bitmapAvailability().available)
  })

  it("does advertise 'region', which this build genuinely produces", () => {
    expect(CAPABILITIES).toContain('region')
  })

  it("does NOT advertise 'answer_questions' — there is no UI that could answer one", () => {
    // The backend uses this flag to decide whether a question is deliverable. Claiming it
    // parks builds on questions nobody can see, let alone answer.
    expect(CAPABILITIES).not.toContain('answer_questions')
  })
})

describe('image evidence', () => {
  it('is a stated absence with a per-capture reason, not an empty field', () => {
    const reason = 'the region was off screen when the screenshot was taken'
    expect(absentImage(reason)).toEqual({ available: false, reason })
  })

  it('carries no asset id when absent — an empty one would read as a failed capture', () => {
    expect('asset_id' in absentImage('nope')).toBe(false)
  })

  it('marks a captured crop present, with no arrival state to wait on', () => {
    // There WAS a distinction here — 'pending_upload' vs 'delivered' — because the bytes
    // travelled after the packet that named them. Upload-first removed the window: an
    // asset_id exists only once the server has stored the pixels, so "taken" and "arrived"
    // are the same moment and a second state would be a lie the readers had to interpret.
    const image = capturedImage({ asset_id: 'as_1', media_type: 'image/webp', w: 4, h: 4, bytes: 9 })
    expect(image.available).toBe(true)
    expect(image.asset_id).toBe('as_1')
    expect('delivery' in image).toBe(false)
  })
})
