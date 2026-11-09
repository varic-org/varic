import { CROP_BUDGET_BYTES, MAX_SHELF_CROP_BYTES, forgetCrops, loadCrop, rawBytes, saveCrop } from '../cropShelf'
import { MAX_CROP_BYTES } from '../../capture/cropRect'
import { beforeEach, describe, expect, it } from 'vitest'

/** `n` raw bytes, encoded the way the crop crosses the message hop. */
const base64Of = (raw: number) => btoa('a'.repeat(raw))

function stubStorage() {
  const area: Record<string, unknown> = {}
  ;(globalThis as any).chrome = {
    storage: {
      session: {
        get: async (key: string | null) =>
          key === null ? { ...area } : { [key]: area[key] },
        set: async (items: Record<string, unknown>) => Object.assign(area, items),
        remove: async (keys: string[]) => keys.forEach((k) => delete area[k]),
      },
    },
  }
  return area
}

beforeEach(stubStorage)

/**
 * THE TWO CAPS MUST MEAN THE SAME THING.
 *
 * `cropRect.MAX_CROP_BYTES` is the encoder's ladder-stop and a mirror of the server's
 * `MAX_ASSET_BYTES`, measured in RAW bytes. This shelf's cap was a separate number compared
 * against `data_base64.length`, which is ~1.33x larger — so a crop between roughly 1.5 and
 * 2 MiB raw passed the encoder, would pass the server, and was refused HERE. The designer was
 * then told their mark had lost its screenshot, which was not even true: delivery is a
 * different path and the pixels still reached storage.
 */
describe('the per-crop cap', () => {
  it('is the encoder cap, not a second number in a second unit', () => {
    expect(MAX_SHELF_CROP_BYTES).toBe(MAX_CROP_BYTES)
  })

  it('measures raw bytes, so a base64 string is decoded before it is compared', () => {
    expect(rawBytes(base64Of(MAX_CROP_BYTES))).toBe(MAX_CROP_BYTES)
    expect(rawBytes(base64Of(1))).toBe(1)
    expect(rawBytes(base64Of(2))).toBe(2)
    expect(rawBytes(base64Of(3))).toBe(3)
    expect(rawBytes('')).toBe(0)
  })

  it('keeps a crop the encoder was willing to produce', async () => {
    const kept = await saveCrop(7, {
      asset_id: 'as_1',
      media_type: 'image/webp',
      data_base64: base64Of(MAX_CROP_BYTES),
    })
    expect(kept).toBe(true)
    expect((await loadCrop(7, 'as_1')).media_type).toBe('image/webp')
  })

  it('still refuses one the encoder would never have produced', async () => {
    const kept = await saveCrop(7, {
      asset_id: 'as_1',
      media_type: 'image/webp',
      data_base64: base64Of(MAX_CROP_BYTES + 1),
    })
    expect(kept).toBe(false)
    expect((await loadCrop(7, 'as_1')).data_base64).toBeUndefined()
  })

  it('refuses an empty crop', async () => {
    expect(await saveCrop(7, { asset_id: 'as_1', media_type: 'image/webp', data_base64: '' })).toBe(false)
  })
})

/**
 * The BUDGET stays in base64 length on purpose: that is what `chrome.storage.session`
 * actually stores, so it is the number the quota is spent in. Only the per-crop cap had to
 * change units — it is the one compared against a cap that lives somewhere else.
 */
describe('the session budget', () => {
  it('refuses the crop that would take the shelf over, rather than evicting an older one', async () => {
    // Three crops at the per-image cap do not fit in the budget; two do. That is the whole
    // relationship between the two numbers, asserted rather than described.
    const biggest = base64Of(MAX_CROP_BYTES)
    expect(biggest.length * 3).toBeGreaterThan(CROP_BUDGET_BYTES)
    expect(biggest.length * 2).toBeLessThanOrEqual(CROP_BUDGET_BYTES)
    for (const id of ['as_1', 'as_2']) {
      expect(await saveCrop(7, { asset_id: id, media_type: 'image/webp', data_base64: biggest })).toBe(true)
    }
    expect(await saveCrop(7, { asset_id: 'as_3', media_type: 'image/webp', data_base64: biggest })).toBe(false)
    // The earlier work is untouched — losing the OLDEST picture to keep the newest is the
    // least defensible way to be over budget, and it would be invisible.
    expect((await loadCrop(7, 'as_1')).data_base64).toHaveLength(biggest.length)
  })

  it('drops a tab’s crops with the tab, and leaves another tab’s alone', async () => {
    await saveCrop(7, { asset_id: 'as_1', media_type: 'image/webp', data_base64: 'aaaa' })
    await saveCrop(8, { asset_id: 'as_1', media_type: 'image/webp', data_base64: 'bbbb' })
    await forgetCrops(7)
    expect((await loadCrop(7, 'as_1')).data_base64).toBeUndefined()
    expect((await loadCrop(8, 'as_1')).data_base64).toBe('bbbb')
  })
})
