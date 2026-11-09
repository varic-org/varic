/**
 * How big a packet is, and whether it will be accepted — asked BEFORE the round trip.
 *
 * WHY THE CLIENT CHECKS A SERVER LIMIT. The ingest endpoint refuses a packet over
 * `MAX_PACKET_BYTES` and refuses the WHOLE submission, which is the worst possible moment to
 * find out: the designer has finished the work, pressed Build, and gets a rejection about a
 * number nothing on screen ever showed them. The bytes are already in hand here. Measuring
 * them costs one pass over a string we are about to build anyway, and it buys a sentence
 * that names the actual size and the actual limit.
 *
 * The server keeps its own check regardless. It must never trust a client it does not
 * control, and an extension is code on somebody else's machine. This one exists so that a
 * designer never meets the server's.
 *
 * WHY BYTES AND NOT `string.length`. The cap is on the request body, and the body is UTF-8.
 * A designer writing a note in Japanese, or pasting an emoji, gets three or four bytes per
 * character — a packet that measures 900k characters can be 1.4 MiB on the wire. Measuring
 * characters would pass it here and fail it there, which is the exact failure this file is
 * for.
 */

/**
 * MUST equal `MAX_PACKET_BYTES` in `services/backend/devtools/extension/ingest.py`.
 * `packetSize.test.ts` asserts it against that file rather than trusting this comment —
 * the mode vocabulary drifted silently once already on a comment exactly like it.
 */
export const MAX_PACKET_BYTES = 1024 * 1024

export interface SizeVerdict {
  bytes: number
  ok: boolean
  /** The sentence to show the designer. Empty when it fits. */
  reason: string
}

export function byteLength(body: string): number {
  return new TextEncoder().encode(body).length
}

/**
 * Will the server take this body?
 *
 * The message names the size, the limit, and the ONE action that helps. It deliberately does
 * not suggest "remove a screenshot": crops never ride the packet, so that advice would send
 * a designer deleting the wrong thing. What makes a packet big is the number of marks and
 * the CSS captured for each element.
 */
export function checkPacketSize(body: string, cap: number = MAX_PACKET_BYTES): SizeVerdict {
  const bytes = byteLength(body)
  if (bytes <= cap) return { bytes, ok: true, reason: '' }
  return {
    bytes,
    ok: false,
    reason:
      `This capture is ${Math.round(bytes / 1024)}KB and the limit is ` +
      `${Math.round(cap / 1024)}KB. Remove a few marks and press Build again — the ` +
      'screenshots are not the problem, they are uploaded separately.',
  }
}
