import { dataUrlToBytes } from './dataUrl'
import type { ContentToWorker, ShotFormat, ViewportShot } from '../types/messages'

/**
 * The page-side handle on the tab bitmap: ask the worker for a screenshot, and decode it.
 *
 * THERE IS NO HELD FRAME ANY MORE. A holder lived here while Measure kept an always-on loupe
 * that followed `pointermove` over a still retaken on every settled scroll. The lens that
 * replaced it (2026-10-13) takes one shot per press of Z and closes the bitmap on release, so
 * nothing decoded outlives the moment it is looked at.
 */

export interface DecodedFrame {
  bitmap: ImageBitmap
  w: number
  h: number
}

/** Longer than any real capture, shorter than a designer's patience with a page that eats clicks. */
export const SHOT_TIMEOUT_MS = 3000
export const SHOT_TIMED_OUT = 'screenshot timed out'
export const SHOT_NO_ANSWER = 'the extension did not answer the screenshot request'

/**
 * A shot that ALWAYS settles, and always as a `ViewportShot`.
 *
 * The worker can be asleep, restarting or gone, and then the message never answers — or
 * answers `undefined`. A shot that never settles leaves the overlay curtained with the hit
 * layer still swallowing clicks, and blocks every shot queued behind it, forever. So the
 * request is raced against a clock, and anything that is not a shot becomes a refused one.
 */
export function settledShot(
  shot: Promise<ViewportShot | null | undefined>,
  wait: (ms: number) => Promise<void>,
  timeoutMs: number = SHOT_TIMEOUT_MS,
): Promise<ViewportShot> {
  const refused = (error: string): ViewportShot => ({ ok: false, error })
  return Promise.race([
    shot.then(
      (answer) => (typeof answer === 'object' && answer !== null && 'ok' in answer ? answer : refused(SHOT_NO_ANSWER)),
      (err: unknown) => refused(String(err)),
    ),
    wait(timeoutMs).then(() => refused(SHOT_TIMED_OUT)),
  ])
}

/** The default shooter: one message to the worker, which owns `captureVisibleTab`. */
export function requestShot(format: ShotFormat = 'png'): Promise<ViewportShot> {
  const message: ContentToWorker = { kind: 'capture-viewport', format }
  return chrome.runtime.sendMessage<ContentToWorker, ViewportShot>(message)
}

/** The default decoder. Bytes-first, so no `fetch(data:)` for a page CSP to refuse. */
export async function decodeShot(dataUrl: string): Promise<DecodedFrame> {
  const decoded = dataUrlToBytes(dataUrl)
  if (decoded === null) throw new Error('the screenshot was not a base64 data URL')
  const blob = new Blob([decoded.bytes.buffer as ArrayBuffer], { type: decoded.media_type })
  const bitmap = await createImageBitmap(blob)
  return { bitmap, w: bitmap.width, h: bitmap.height }
}
