import { describe, expect, it } from 'vitest'
import { SHOT_NO_ANSWER, SHOT_TIMED_OUT, SHOT_TIMEOUT_MS, settledShot } from '../tabBitmap'
import { cleanShot } from '../cleanShot'
import { createShotQueue } from '../shotQueue'
import type { ViewportShot } from '../../types/messages'

/**
 * A SHOT THAT NEVER SETTLES. The worker can be asleep, restarting or gone, and then the
 * screenshot message is never answered. While a picker's shot is out the overlay is curtained
 * and the hit layer still swallows every click — so an unanswered shot was a customer's page
 * that could not be clicked and showed nothing, with every later shot queued behind it, forever.
 */
const never = new Promise<ViewportShot>(() => undefined)
const good: ViewportShot = { ok: true, data_url: 'data:image/png;base64,AA==', taken_at: 1 }

function clock() {
  const timers: Array<() => void> = []
  return {
    wait: (_ms: number) => new Promise<void>((resolve) => timers.push(resolve)),
    expire: () => timers.splice(0).forEach((fire) => fire()),
  }
}

describe('a shot always settles', () => {
  it('is the shot itself when the worker answers', async () => {
    expect(await settledShot(Promise.resolve(good), clock().wait)).toBe(good)
  })

  it('is a refused shot, with a reason, after three seconds of silence', async () => {
    const c = clock()
    const shot = settledShot(never, c.wait)
    c.expire()
    expect(SHOT_TIMEOUT_MS).toBe(3000)
    expect(await shot).toEqual({ ok: false, error: SHOT_TIMED_OUT })
    expect(SHOT_TIMED_OUT).toBe('screenshot timed out')
  })

  it.each([undefined, null])('is a refused shot when the answer is %s — a worker that woke with nothing to say', async (answer) => {
    expect(await settledShot(Promise.resolve(answer), clock().wait)).toEqual({ ok: false, error: SHOT_NO_ANSWER })
  })

  it('is a refused shot when the message itself rejects — it never throws', async () => {
    const shot = await settledShot(Promise.reject(new Error('Extension context invalidated')), clock().wait)
    expect(shot.ok).toBe(false)
    expect(shot.ok === false && shot.error).toContain('Extension context invalidated')
  })
})

describe('a silent worker does not strand the page', () => {
  it('the curtain comes down and the next shot in the queue is taken', async () => {
    const c = clock()
    let now = 0
    let curtain = false
    const queue = createShotQueue({ now: () => now, wait: async (ms) => void (now += ms) })
    const shoot = (answer: Promise<ViewportShot>) => () =>
      cleanShot({
        hide: () => void (curtain = true),
        show: () => void (curtain = false),
        yieldFrame: async () => undefined,
        shoot: () => settledShot(answer, c.wait),
      })
    const stuck = queue.run(shoot(never))
    const next = queue.run(shoot(Promise.resolve(good)))
    await Promise.resolve()
    await Promise.resolve()
    expect(curtain).toBe(true)
    c.expire()
    expect(await stuck).toEqual({ ok: false, error: SHOT_TIMED_OUT })
    expect(await next).toBe(good)
    expect(curtain).toBe(false)
  })
})
