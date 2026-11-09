/**
 * `data:` URL ↔ bytes, done by hand.
 *
 * `fetch(dataUrl)` is the one-liner and it is the wrong call here: this code runs inside the
 * customer's page, under the customer's Content-Security-Policy, and a `connect-src` that does
 * not list `data:` turns the loupe and every crop into a console error on exactly the security-
 * conscious sites most likely to be someone's production app. Decoding it ourselves has no
 * network step for a policy to have an opinion about.
 */

export interface DecodedDataUrl {
  media_type: string
  bytes: Uint8Array
}

/** Returns null for anything that is not a base64 `data:` URL — including a bare http one. */
export function dataUrlToBytes(url: string): DecodedDataUrl | null {
  const match = /^data:([^;,]*)(;[^,]*)?,/.exec(url)
  if (match === null) return null
  if ((match[2] ?? '').includes('base64') === false) return null
  const binary = atob(url.slice(match[0].length))
  const bytes = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i)
  return { media_type: match[1] === '' ? 'text/plain' : match[1], bytes }
}

/** Chunked, because `String.fromCharCode(...bytes)` blows the argument limit past ~100KB. */
export function bytesToDataUrl(bytes: Uint8Array, mediaType: string): string {
  let binary = ''
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  }
  return `data:${mediaType};base64,${btoa(binary)}`
}
