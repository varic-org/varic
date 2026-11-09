/**
 * THE PIXEL SEAM — flipped open on 2026-08-22.
 *
 * Everything that needs a real bitmap of the visible tab asks here: §6.2's loupe, §7.1's
 * region crop, and §2's Start/Capture pixel witness. Until this build the answer was "no",
 * because `chrome.tabs.captureVisibleTab` needs a manifest permission the extension did not
 * request. The capability is worth the permission, so the manifest now requests
 * **`activeTab`** and this seam answers yes.
 *
 * `activeTab` AND NOT `tabs`, deliberately. `tabs` is standing read access to every tab in the
 * browser for the life of the install. `activeTab` is granted by the user's own click on the
 * toolbar action, covers only the tab they clicked on, and lapses on navigation. Our flow
 * *begins* with that click, so the grant is one the interaction already earns rather than one
 * the install demands up front.
 *
 * The consequence of a lapsing grant is that a bitmap is ORDINARILY unavailable — the tab
 * navigated, the page is a `chrome://` URL, the window is minimised. So the absence path below
 * did not go away when the seam opened; it stopped being a build-wide fact and became a
 * per-capture one, which is why `absentImage` now takes the reason instead of owning it.
 */

/**
 * The manifest permissions that would grant a bitmap. Either would; we request the narrower.
 * `bitmapSource.test.ts` asserts this against manifest.json in BOTH directions — the seam
 * cannot claim a capability the manifest does not buy, and the manifest cannot carry a
 * permission the seam does not use.
 */
export const BITMAP_PERMISSIONS = ['activeTab', 'tabs']

/** The one we actually request. Narrower, gesture-scoped, and expiring. */
export const BITMAP_PERMISSION = 'activeTab'

export type BitmapAvailability =
  | { available: true }
  | { available: false; reason: string }

export function bitmapAvailability(): BitmapAvailability {
  return { available: true }
}

/** Shown in the lens's place when a frame genuinely could not be taken. Marked, not faked. */
export const MAGNIFIER_UNAVAILABLE_LABEL = 'Magnifier unavailable here'

/**
 * The image field on an area entry. Its shape is the same whether or not a bitmap exists, so
 * a consumer branches on `available` rather than on the presence of a key — an absent key
 * and a failed capture are different facts and the resolver must be able to tell them apart.
 *
 * `delivery` is the third fact, and it is separate on purpose: a crop that was TAKEN and a
 * crop that has ARRIVED are not the same thing, and the upload endpoint is the next wave's
 * work (`capture/cropAsset.ts`). Without this field a packet referencing an asset id nobody
 * has uploaded would read exactly like one referencing an asset that is sitting in storage.
 */

export interface ImageEvidence {
  available: boolean
  reason?: string
  asset_id?: string
  media_type?: string
  w?: number
  h?: number
  bytes?: number
  /**
   * Whether the worker kept these bytes, so the panel can SHOW the crop and so the picture
   * survives the page it was taken on.
   *
   * `false` is not a capture failure — the shot was taken and it is in the packet. It means
   * this mark can no longer be asked about later (a question is a choice between pictures),
   * so it will be reported in the pull request instead. Undefined while the answer is still
   * in flight; the panel treats that as "not yet", never as "no".
   */
  shelved?: boolean
}

/** A stated absence. The reason is per-capture now, so the caller must supply one. */
export function absentImage(reason: string): ImageEvidence {
  return { available: false, reason }
}

export interface CapturedImage {
  asset_id: string
  media_type: string
  w: number
  h: number
  bytes: number
}

export function capturedImage(image: CapturedImage): ImageEvidence {
  return { available: true, ...image }
}
