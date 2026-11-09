import { describe, it, expect } from 'vitest'
import { isNewer, updateState, updateChip } from '../updateNotice'

describe('isNewer', () => {
  it('sees a newer published build', () => {
    expect(isNewer('0.2.0', '0.1.0')).toBe(true)
    expect(isNewer('1.0.0', '0.9.9')).toBe(true)
    expect(isNewer('0.2.1', '0.2.0')).toBe(true)
  })

  it('compares numerically, not as text — 0.10.0 is newer than 0.9.0', () => {
    // The string comparison every version check gets wrong: "0.10.0" < "0.9.0" is TRUE
    // lexically, so a naive check goes quiet at exactly the release that needed it.
    expect(isNewer('0.10.0', '0.9.0')).toBe(true)
  })

  it('is false for equal builds', () => {
    expect(isNewer('0.2.0', '0.2.0')).toBe(false)
  })

  it('NEVER sends a developer backwards from a locally-built newer version', () => {
    expect(isNewer('0.2.0', '0.3.0')).toBe(false)
  })

  it('treats a shorter version as zero-padded, not as smaller', () => {
    expect(isNewer('0.2', '0.2.0')).toBe(false)
    expect(isNewer('0.2.1', '0.2')).toBe(true)
  })

  it('refuses to guess at unparseable versions', () => {
    expect(isNewer('0.2.0-beta', '0.1.0')).toBe(false)
    expect(isNewer('', '0.1.0')).toBe(false)
    expect(isNewer('latest', '0.1.0')).toBe(false)
  })
})

describe('updateState', () => {
  it('is stale when the published build is newer', () => {
    expect(updateState('0.1.0', { version: '0.2.0' })).toEqual({
      kind: 'stale',
      running: '0.1.0',
      available: '0.2.0',
    })
  })

  it('is current when they match', () => {
    expect(updateState('0.2.0', { version: '0.2.0' })).toEqual({ kind: 'current' })
  })

  it('is unknown — never stale — when the fetch produced nothing', () => {
    // The whole point: offline, a 404, or the `local` lane must not be able to claim a
    // designer's build is out of date. A false alarm burns the true one.
    expect(updateState('0.1.0', null)).toEqual({ kind: 'unknown' })
  })

  it('is unknown when the manifest carries no usable version', () => {
    expect(updateState('0.1.0', {})).toEqual({ kind: 'unknown' })
    expect(updateState('0.1.0', { version: 42 })).toEqual({ kind: 'unknown' })
    expect(updateState('0.1.0', { version: 'latest' })).toEqual({ kind: 'unknown' })
  })
})

describe('updateChip', () => {
  it('says nothing at all when there is nothing to say', () => {
    expect(updateChip({ kind: 'current' })).toBeNull()
    expect(updateChip({ kind: 'unknown' })).toBeNull()
  })

  it('names the running build and what to do about it', () => {
    const chip = updateChip({ kind: 'stale', running: '0.1.0', available: '0.2.0' })
    expect(chip).not.toBeNull()
    expect(chip!.text).toBe('v0.1.0 · update')
    // The hover must carry the Reload step: re-downloading alone changes nothing until
    // Chrome re-reads the folder, and that is the step people skip.
    expect(chip!.title).toContain('v0.2.0')
    expect(chip!.title).toContain('Reload')
  })
})
