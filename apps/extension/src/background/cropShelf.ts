/**
 * The crop bytes, shelved in the worker so a picture outlives the page it was taken on.
 *
 * WHY THEY MOVED HERE. The shelf was a `Map` in the content script, which meant two things
 * nobody had said out loud: the pixels died on any navigation, and the PANEL could never see
 * them. The second is why a designer selects a region, a real screenshot is taken with the
 * overlay hidden — and the panel shows them a text row with a glyph. They had no way to
 * confirm what they had captured until the pull request.
 *
 * WHY A BUDGET. `chrome.storage.session` is finite and one 1600px WebP crop is 60–300KB of
 * base64. A designer with a dozen marks can exhaust it. The alternative to a budget is a
 * write that fails somewhere inside Chrome and a picture that is simply gone, which is the
 * silent downgrade this file exists to prevent.
 *
 * WHAT `kept: false` COSTS, exactly. This shelf is the PREVIEW copy: it is what lets the
 * panel draw the screenshot and what makes it survive a navigation. It is NOT the delivery
 * path — `shelveCrop` uploads from the content script's own copy of the bytes — so a
 * refusal here does not stop the pixels reaching the build. The mark loses its thumbnail in
 * the panel, and nothing else. (It is also not the difference between a mark being asked
 * about and reported: this client does not declare `answer_questions` at all — see
 * CAPABILITIES in packetDraft.ts — so nothing it sends is ever asked about either way.)
 */
import { MAX_CROP_BYTES } from '../capture/cropRect'

const CROP_PREFIX = 'varic_crop_'

/**
 * Roughly 8MB of the session area, leaving room for drafts and the token. Counted in BASE64
 * LENGTH, because that is the form the bytes are stored in and therefore what the quota is
 * actually spent in.
 */
export const CROP_BUDGET_BYTES = 8 * 1024 * 1024

/**
 * The per-image cap, and it is THE SAME NUMBER IN THE SAME UNIT as the encoder's.
 *
 * It used to be `CROP_BUDGET_BYTES / 4` — also 2 MiB, but compared against
 * `data_base64.length`, which is about 1.33x the raw size. So a crop between roughly 1.5 and
 * 2 MiB raw cleared the encoder ladder (`cropImage.ts`, against `cropRect.MAX_CROP_BYTES`),
 * would clear the server (`extension_assets.MAX_ASSET_BYTES`, the same 2 MiB), and was
 * refused HERE — two constants with one name measuring two different things. Comparing like
 * with like is the fix; importing the encoder's constant is what stops them drifting again.
 *
 * The budget above is deliberately NOT converted: it bounds storage, and storage is base64.
 */
export const MAX_SHELF_CROP_BYTES = MAX_CROP_BYTES

/**
 * Raw byte count of a base64 string, without decoding it. 4 characters carry 3 bytes, less
 * whatever the padding stands in for.
 */
export function rawBytes(base64: string): number {
  if (base64.length === 0) return 0
  const padding = base64.endsWith('==') ? 2 : base64.endsWith('=') ? 1 : 0
  return Math.floor((base64.length * 3) / 4) - padding
}

export interface ShelfEntry {
  media_type: string
  data_base64: string
}

function cropKey(tabId: number, assetId: string): string {
  return `${CROP_PREFIX}${tabId}_${assetId}`
}

async function usedBytes(): Promise<number> {
  const all = (await chrome.storage.session.get(null)) as Record<string, unknown>
  let total = 0
  for (const [key, value] of Object.entries(all)) {
    if (!key.startsWith(CROP_PREFIX)) continue
    const entry = value as ShelfEntry | undefined
    total += entry?.data_base64?.length ?? 0
  }
  return total
}

/**
 * Shelve one crop. Returns whether the bytes were actually kept.
 *
 * Refuses rather than evicting. Dropping somebody else's older crop to make room for this one
 * would silently take the picture off a mark the designer made earlier and can still see in
 * the list — losing the OLDEST work to keep the newest is the least defensible way to be over
 * budget, and it would be invisible.
 */
export async function saveCrop(
  tabId: number,
  crop: { asset_id: string; media_type: string; data_base64: string },
): Promise<boolean> {
  // Two questions in two units: is this ONE image bigger than an image may be (raw bytes,
  // the unit the encoder and the server both use), and does what it costs to STORE it fit in
  // what is left (base64 length, the unit the session area is spent in).
  const stored = crop.data_base64.length
  if (stored === 0 || rawBytes(crop.data_base64) > MAX_SHELF_CROP_BYTES) return false
  if ((await usedBytes()) + stored > CROP_BUDGET_BYTES) return false
  try {
    await chrome.storage.session.set({
      [cropKey(tabId, crop.asset_id)]: {
        media_type: crop.media_type,
        data_base64: crop.data_base64,
      } satisfies ShelfEntry,
    })
    return true
  } catch {
    // Chrome refused the write anyway — over quota by its own accounting, or the area is
    // unavailable. Same answer as refusing it ourselves: the mark keeps everything except
    // its picture, and something visible says so.
    return false
  }
}

export async function loadCrop(
  tabId: number,
  assetId: string,
): Promise<{ kind: 'crop-loaded'; asset_id: string; media_type?: string; data_base64?: string }> {
  const key = cropKey(tabId, assetId)
  const got = await chrome.storage.session.get(key)
  const entry = got[key] as ShelfEntry | undefined
  return entry === undefined
    ? { kind: 'crop-loaded', asset_id: assetId }
    : { kind: 'crop-loaded', asset_id: assetId, ...entry }
}

/** Every crop belonging to one tab, dropped with it. */
export async function forgetCrops(tabId: number): Promise<void> {
  const all = (await chrome.storage.session.get(null)) as Record<string, unknown>
  const mine = Object.keys(all).filter((k) => k.startsWith(`${CROP_PREFIX}${tabId}_`))
  if (mine.length > 0) await chrome.storage.session.remove(mine)
}
