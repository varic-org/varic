import { cleanShot } from '../cleanShot'
import { describe, expect, it } from 'vitest'

/**
 * `captureVisibleTab` photographs the composited tab, our shadow root included. If the overlay
 * is not hidden, a region crop contains the pink box the designer drew around the thing they
 * wanted a picture of, and the pixel witness compares two frames that differ by our own hint
 * pill. And if the overlay is not RESTORED, the designer is left with an armed capture mode
 * they can no longer see, on somebody else's page.
 */
describe('taking a shot without the overlay in it', () => {
  it('hides, yields a frame, shoots, and restores — in that order', async () => {
    const order: string[] = []
    await cleanShot({
      hide: () => order.push('hide'),
      show: () => order.push('show'),
      yieldFrame: async () => void order.push('yield'),
      shoot: async () => {
        order.push('shoot')
        return { ok: true, data_url: 'x', taken_at: 1 }
      },
    })
    expect(order).toEqual(['hide', 'yield', 'shoot', 'show'])
  })

  it('restores the overlay when the shot rejects', async () => {
    let shown = false
    await expect(
      cleanShot({
        hide: () => {},
        show: () => (shown = true),
        yieldFrame: async () => {},
        shoot: () => Promise.reject(new Error('no activeTab')),
      }),
    ).rejects.toThrow('no activeTab')
    expect(shown).toBe(true)
  })

  it('restores the overlay when the yield itself rejects', async () => {
    let shown = false
    let shot = false
    await expect(
      cleanShot({
        hide: () => {},
        show: () => (shown = true),
        yieldFrame: () => Promise.reject(new Error('detached')),
        shoot: async () => {
          shot = true
          return { ok: true, data_url: 'x', taken_at: 1 }
        },
      }),
    ).rejects.toThrow('detached')
    expect(shown).toBe(true)
    expect(shot).toBe(false)
  })

  it('passes a refused shot straight back — a stated absence is not an error', async () => {
    const result = await cleanShot({
      hide: () => {},
      show: () => {},
      yieldFrame: async () => {},
      shoot: async () => ({ ok: false, error: 'chrome:// pages cannot be captured' }),
    })
    expect(result).toEqual({ ok: false, error: 'chrome:// pages cannot be captured' })
  })
})
