import { capturedImage } from './bitmapSource'
import type { AssetRef } from '../types/packet'
import type { AssetUploadResult } from '../types/messages'
import type { CropBytes } from './cropImage'
import type { ImageEvidence } from './bitmapSource'
import type { PacketDraft } from '../packet/packetDraft'

/**
 * WHERE THE CROP BYTES GO — and they go FIRST.
 *
 * THE BYTES ARE NOT IN THE PACKET, and that is not a style preference. The ingest endpoint's
 * contract is `MAX_PACKET_BYTES = 1 MiB` (`services/backend/devtools/extension/ingest.py`) and
 * it rejects the whole submission over it. One 1600px WebP crop is 60-300KB of base64; three
 * marks on a page would take a build that is otherwise perfect and fail it outright, at the
 * one moment the designer has nothing left to try.
 *
 * SO THEY TRAVEL AHEAD OF IT. `shelveCrop` uploads at drag-end and the SERVER names the
 * result; the packet then carries only names that already resolve. The reverse order — mint
 * an id, declare it, submit, upload afterwards — is what this file used to do, and it meant
 * dispatch could hand the build to an agent while the pixels were still in flight. Every
 * reader treats an unarrived asset as ABSENT, so the mark reached the agent with no picture
 * and it read as the agent ignoring a screenshot. There is no `pending_upload` any more
 * because there is no window in which a name refers to nothing.
 *
 * The shelf that remains is the PREVIEW copy: the panel draws a thumbnail from it and it is
 * what survives a navigation. The pixels the build uses are already on the server.
 */
export interface ShelvedCrop {
  ref: AssetRef
  bytes: Uint8Array
  /**
   * THE SAME OBJECT the entry's `intent.image` holds. Kept so delivery can be recorded by
   * mutating it: the entry was built minutes before the upload and there is no path back to
   * it from here. Copying the evidence instead would flip a flag nobody reads.
   */
  image: ImageEvidence
}

const shelf = new Map<string, ShelvedCrop>()

/**
 * `crypto.subtle` exists only in a secure context, and this code runs on `http://` pages too
 * (the manifest injects on both schemes, deliberately — a designer's local dev server is
 * plain http more often than not). Rather than fake a digest, an insecure page says so in the
 * field. The server verifies integrity only when the value is 64 hex characters, and treats
 * this sentinel as NOT PROVIDED rather than as a mismatch (`devtools/extension/assets.py`).
 */
export const NO_DIGEST = 'unavailable:no-subtle-crypto'

export async function digestOf(bytes: Uint8Array): Promise<string> {
  const subtle = globalThis.crypto?.subtle
  if (subtle === undefined) return NO_DIGEST
  const buffer = new Uint8Array(bytes).buffer
  const hash = await subtle.digest('SHA-256', buffer)
  return [...new Uint8Array(hash)].map((b) => b.toString(16).padStart(2, '0')).join('')
}


/**
 * Upload the pixels, then park them under the name the STORE gave back.
 *
 * UPLOAD HAPPENS HERE, at drag-end, and not at Build. The bytes must exist before anything
 * references them: a packet carries names, and a name is only worth carrying if it already
 * resolves. Doing it at drag-end also puts the round trip in the window the designer spends
 * writing the note, instead of stacking N sequential uploads in front of the one action
 * that should feel decisive.
 *
 * A FAILED UPLOAD IS NOT A FAILED MARK. The evidence comes back `available: false`, so the
 * mark is made and simply carries no picture — which is exactly what the agent is told, and
 * what the PR body says per mark. The alternative, refusing the mark, spends a designer's
 * work on a network blip.
 */
export async function shelveCrop(
  crop: CropBytes,
  role: AssetRef['role'] = 'crop',
): Promise<ImageEvidence> {
  const sha256 = await digestOf(crop.bytes)
  const reply = await sendUpload(crop, role, sha256)
  if (!reply.ok || !reply.asset_id) {
    return { available: false }
  }
  const assetId = reply.asset_id
  const ref: AssetRef = {
    asset_id: assetId,
    role,
    media_type: crop.media_type,
    w: crop.w,
    h: crop.h,
    bytes: crop.bytes.length,
    sha256,
  }
  const image = capturedImage({
    asset_id: assetId,
    media_type: ref.media_type,
    w: ref.w,
    h: ref.h,
    bytes: ref.bytes,
  })
  shelf.set(assetId, { ref, bytes: crop.bytes, image })
  // ALSO to the worker: the in-page shelf dies with the page, and the PANEL cannot read it
  // at all. Sending the bytes across is what lets a designer see the screenshot they just
  // took, and what keeps the picture when they walk to another page and back. This is the
  // PREVIEW path only — the pixels the build uses are already on the server.
  void mirrorToWorker(assetId, ref.media_type, crop.bytes)
  return image
}

async function sendUpload(
  crop: CropBytes,
  role: string,
  sha256: string,
): Promise<AssetUploadResult> {
  try {
    return (await chrome.runtime.sendMessage({
      kind: 'create-asset',
      role,
      w: crop.w,
      h: crop.h,
      sha256,
      data_base64: toBase64(crop.bytes),
    })) as AssetUploadResult
  } catch (err: unknown) {
    // A worker that was asleep, torn down mid-flight, or reloaded. The mark still gets
    // made; it just carries no picture.
    return {
      ok: false,
      error: String(err),
      detail: 'Varic lost contact with its background worker while uploading this screenshot.',
      retryable: true,
    }
  }
}

/**
 * Hand a crop to the worker's shelf, and record on the evidence whether it was kept.
 *
 * Fire-and-forget, and `kept === false` is a real outcome rather than a failure: the session
 * area is finite. What it costs is the PREVIEW — the worker's shelf is what the panel draws
 * a thumbnail from and what survives a navigation. Delivery is a separate path off the copy
 * held here, so the pixels still reach the build. `image.shelved` is what the panel reads.
 */
async function mirrorToWorker(
  assetId: string,
  mediaType: string,
  bytes: Uint8Array,
): Promise<void> {
  try {
    const reply = await chrome.runtime.sendMessage<unknown, { kept?: boolean }>({
      kind: 'crop-save',
      asset_id: assetId,
      media_type: mediaType,
      data_base64: toBase64(bytes),
    })
    const entry = shelf.get(assetId)
    if (entry !== undefined) entry.image.shelved = reply?.kept === true
  } catch {
    const entry = shelf.get(assetId)
    if (entry !== undefined) entry.image.shelved = false
  }
}

/**
 * Put the crop's reference on the packet. Idempotent: an element crop-referenced by two
 * entries is one asset, and a duplicated AssetRef would have the uploader send it twice.
 */
export function attachAsset(draft: PacketDraft, image: ImageEvidence): void {
  const assetId = image.asset_id
  if (assetId === undefined) return
  const shelved = shelf.get(assetId)
  if (shelved === undefined) return
  if (draft.assets.some((ref) => ref.asset_id === assetId)) return
  draft.assets.push(shelved.ref)
}

export function shelvedCrops(): ShelvedCrop[] {
  return [...shelf.values()]
}

export function clearShelf(): void {
  shelf.clear()
}

function toBase64(bytes: Uint8Array): string {
  let binary = ''
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  }
  return btoa(binary)
}
