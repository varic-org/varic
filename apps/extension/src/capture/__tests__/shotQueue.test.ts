import { describe, expect, it } from 'vitest'
import { SHOT_FLOOR_MS, createShotQueue } from '../shotQueue'

/**
 * The lens (hold Z) and a pick's crop can be asked for within milliseconds of each other.
 * Each is hide-the-overlay, photograph, show-the-overlay; run together, the first one's
 * "show" lands inside the second one's photograph. And Chrome refuses a third screenshot in
 * a second — which would be the crop, the one that is evidence.
 */
function harness() {
  let now = 1000
  const starts: number[] = []
  let running = 0
  let overlapped = false
  const queue = createShotQueue({
    now: () => now,
    wait: async (ms) => {
      now += ms
    },
  })
  const shot = (label: string, takes = 120) => async (): Promise<string> => {
    starts.push(now)
    running++
    if (running > 1) overlapped = true
    await Promise.resolve()
    now += takes
    running--
    return label
  }
  return { queue, shot, starts, overlapped: () => overlapped }
}

describe('the screenshot queue', () => {
  it('never runs two shots at once', async () => {
    const h = harness()
    const results = await Promise.all([h.queue.run(h.shot('lens')), h.queue.run(h.shot('crop')), h.queue.run(h.shot('crop2'))])
    expect(results).toEqual(['lens', 'crop', 'crop2'])
    expect(h.overlapped()).toBe(false)
  })

  it('keeps captures 600ms apart, so three can never land in one of Chrome`s one-second windows', async () => {
    const h = harness()
    await Promise.all([h.queue.run(h.shot('a')), h.queue.run(h.shot('b')), h.queue.run(h.shot('c'))])
    expect(SHOT_FLOOR_MS).toBe(600)
    expect(h.starts[1] - h.starts[0]).toBeGreaterThanOrEqual(600)
    expect(h.starts[2] - h.starts[0]).toBeGreaterThan(1000)
  })

  it('measures the gap from when the capture call was really made, not from when the turn came', async () => {
    let now = 0
    const captures: number[] = []
    const queue = createShotQueue({
      now: () => now,
      wait: async (ms) => {
        now += ms
      },
    })
    // Each shot spends 80ms raising the curtain before it calls the capture.
    const shot = async (stamp: () => void): Promise<void> => {
      now += 80
      stamp()
      captures.push(now)
      now += 100
    }
    await Promise.all([queue.run(shot), queue.run(shot), queue.run(shot)])
    expect(captures[1] - captures[0]).toBeGreaterThanOrEqual(600)
    expect(captures[2] - captures[1]).toBeGreaterThanOrEqual(600)
  })

  /**
   * Twenty re-picks in a second used to be twenty-one screenshots and ten seconds of the
   * overlay blinking, with the live pick's crop at the back of the line.
   */
  it('a burst of superseded crops takes two shots, not twenty', async () => {
    const h = harness()
    let current = 0
    const asked = [h.queue.run(h.shot('crop0'), () => current === 0)]
    // The first click's shot is already out when the other nineteen clicks arrive.
    await Promise.resolve()
    for (let i = 1; i < 20; i++) {
      current = i
      asked.push(h.queue.run(h.shot(`crop${i}`), () => current === i))
    }
    const results = await Promise.all(asked)
    expect(h.starts).toHaveLength(2)
    expect(results[0]).toBe('crop0')
    expect(results[19]).toBe('crop19')
    expect(results.slice(1, 19).every((r) => r === null)).toBe(true)
  })

  it('a burst spread over a second still costs the first shot and the last, not one per floor', async () => {
    // Hand-paced: a re-pick every 45ms for 0.9s. Each pick is "current" for 45ms, so a shot
    // that had to queue is asked again after a beat before it is believed.
    let now = 0
    let current = 0
    const taken: number[] = []
    const sleepers: Array<{ at: number; wake: () => void }> = []
    const queue = createShotQueue({
      now: () => now,
      wait: (ms) => new Promise<void>((wake) => sleepers.push({ at: now + ms, wake })),
    })
    const asked: Array<Promise<unknown>> = []
    const shot = (i: number) => async (): Promise<number> => {
      taken.push(i)
      await new Promise<void>((wake) => sleepers.push({ at: now + 120, wake }))
      return i
    }
    for (let t = 0; t <= 3000; t += 5) {
      now = t
      if (t % 45 === 0 && t / 45 < 20) {
        current = t / 45
        const mine = current
        asked.push(queue.run(shot(mine), () => current === mine))
      }
      for (const s of sleepers.splice(0)) {
        if (s.at <= now) s.wake()
        else sleepers.push(s)
      }
      for (let i = 0; i < 6; i++) await Promise.resolve()
    }
    await Promise.all(asked)
    expect(taken).toEqual([0, 19])
  })

  it('a lone shot is never held back by the settle', async () => {
    const h = harness()
    await h.queue.run(h.shot('pick', 900))
    await h.queue.run(h.shot('next pick'))
    expect(h.starts[1] - h.starts[0]).toBe(900)
  })

  it('goes quiet at once when everything queued is abandoned — a disarm', async () => {
    const h = harness()
    let armed = true
    const asked = [h.queue.run(h.shot('a')), h.queue.run(h.shot('b'), () => armed), h.queue.run(h.shot('c'), () => armed)]
    armed = false
    expect(await Promise.all(asked)).toEqual(['a', null, null])
    expect(h.starts).toHaveLength(1)
  })

  it('does not hold back a shot that comes after a quiet spell', async () => {
    const h = harness()
    await h.queue.run(h.shot('a', 900))
    await h.queue.run(h.shot('b'))
    expect(h.starts[1] - h.starts[0]).toBe(900)
  })

  it('drops a lens shot nobody wants by the time its turn comes — and never takes it', async () => {
    const h = harness()
    let zHeld = true
    const first = h.queue.run(h.shot('crop'))
    const lens = h.queue.run(h.shot('lens'), () => zHeld)
    zHeld = false
    expect(await first).toBe('crop')
    expect(await lens).toBeNull()
    expect(h.starts).toHaveLength(1)
  })

  it('drops one that stops being wanted while it waits out the floor', async () => {
    let now = 0
    let wanted = true
    let taken = 0
    const queue = createShotQueue({
      now: () => now,
      wait: async (ms) => {
        now += ms
        wanted = false
      },
    })
    await queue.run(async () => ++taken)
    expect(await queue.run(async () => ++taken, () => wanted)).toBeNull()
    expect(taken).toBe(1)
  })

  it('a crop passes no condition and is always taken', async () => {
    const h = harness()
    const lens = h.queue.run(h.shot('lens'))
    const crop = h.queue.run(h.shot('crop'))
    expect(await lens).toBe('lens')
    expect(await crop).toBe('crop')
  })

  it('a shot that fails does not stall the ones behind it', async () => {
    const h = harness()
    const broken = h.queue.run(async () => {
      throw new Error('activeTab has lapsed')
    })
    const next = h.queue.run(h.shot('crop'))
    await expect(broken).rejects.toThrow('activeTab has lapsed')
    expect(await next).toBe('crop')
  })
})
