import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { MAX_PACKET_BYTES, byteLength, checkPacketSize } from '../packetSize'

/**
 * The cap is enforced in two places on purpose — here so the designer is told before
 * anything is sent, and on the server because it must never trust a client it does not
 * control. Two places means they can disagree, which is what the parity test is for.
 */

describe('measuring a packet', () => {
  it('counts BYTES, not characters', () => {
    // The cap is on the request body and the body is UTF-8. A note in Japanese is three
    // bytes per character: measuring characters would pass a packet here that the server
    // then rejects, which is the exact failure this module exists to prevent.
    expect(byteLength('abc')).toBe(3)
    expect(byteLength('日本語')).toBe(9)
    expect(byteLength('🎯')).toBe(4)
  })

  it('accepts a body at exactly the cap', () => {
    // The server's check is `>` the cap, so the boundary must not be off by one here or a
    // packet the server would take is refused locally.
    const verdict = checkPacketSize('x'.repeat(MAX_PACKET_BYTES))
    expect(verdict.ok).toBe(true)
    expect(verdict.reason).toBe('')
  })

  it('refuses one byte over, and says what to do about it', () => {
    const verdict = checkPacketSize('x'.repeat(MAX_PACKET_BYTES + 1))
    expect(verdict.ok).toBe(false)
    expect(verdict.reason).toContain('Remove a few marks')
    // Names the real numbers. "Too large" without them is a message a designer cannot act
    // on and cannot report usefully.
    expect(verdict.reason).toContain('1024KB')
  })

  it('does not blame the screenshots', () => {
    // Crops never ride the packet, so "remove a screenshot" would send a designer deleting
    // the wrong thing — and deleting a crop cannot make the packet smaller.
    const verdict = checkPacketSize('x'.repeat(MAX_PACKET_BYTES + 1))
    expect(verdict.reason).toContain('uploaded separately')
  })
})

describe('the cap matches the backend', () => {
  /**
   * A comment saying "keep these in sync" has already failed once in this codebase — the
   * capture-mode vocabulary drifted and every entry took the unknown-mode path silently.
   * This reads the Python.
   */
  it('MAX_PACKET_BYTES equals devtools/extension/ingest.py MAX_PACKET_BYTES', () => {
    const here = dirname(dirname(fileURLToPath(import.meta.url)))
    const repoRoot = join(here, '..', '..', '..', '..')
    const py = readFileSync(join(repoRoot, 'services/backend/devtools/extension/ingest.py'), 'utf8')
    const found = /^MAX_PACKET_BYTES = (.+)$/m.exec(py)
    expect(found, 'MAX_PACKET_BYTES not found in extension_ingest.py').not.toBeNull()
    // `1024 * 1024` — evaluated rather than string-matched, so either side may be written
    // however reads best without breaking the check.
    const server = (found as RegExpExecArray)[1]
      .split('*')
      .map((part) => Number(part.trim()))
      .reduce((a, b) => a * b, 1)
    expect(MAX_PACKET_BYTES).toBe(server)
  })
})
