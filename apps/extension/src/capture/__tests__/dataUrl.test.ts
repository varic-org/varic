import { bytesToDataUrl, dataUrlToBytes } from '../dataUrl'
import { describe, expect, it } from 'vitest'

/**
 * Decoded by hand rather than with `fetch(dataUrl)` because this runs under the customer's
 * CSP, and a `connect-src` that does not list `data:` would break every crop on exactly the
 * security-conscious sites most likely to be somebody's production app.
 */
describe('data URL round trip', () => {
  it('survives a round trip byte for byte', () => {
    const bytes = new Uint8Array([0, 1, 127, 128, 255, 42])
    const url = bytesToDataUrl(bytes, 'image/webp')
    expect(url.startsWith('data:image/webp;base64,')).toBe(true)
    expect([...(dataUrlToBytes(url) as { bytes: Uint8Array }).bytes]).toEqual([...bytes])
  })

  it('reads back the media type', () => {
    expect(dataUrlToBytes('data:image/png;base64,QUJD')?.media_type).toBe('image/png')
  })

  it('handles a payload past the fromCharCode argument limit', () => {
    // 200KB — a real crop. The naive `String.fromCharCode(...bytes)` throws around 100KB.
    const bytes = new Uint8Array(200_000)
    for (let i = 0; i < bytes.length; i++) bytes[i] = i % 256
    const decoded = dataUrlToBytes(bytesToDataUrl(bytes, 'image/webp'))
    expect(decoded?.bytes.length).toBe(200_000)
    expect(decoded?.bytes[199_999]).toBe(bytes[199_999])
  })

  it('refuses anything that is not a base64 data URL', () => {
    expect(dataUrlToBytes('https://example.com/a.png')).toBeNull()
    expect(dataUrlToBytes('data:text/plain,hello')).toBeNull()
    expect(dataUrlToBytes('')).toBeNull()
  })
})
