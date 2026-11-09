import { describe, expect, it } from 'vitest'
import { createLensFrames } from '../lensFrames'

/**
 * The lens takes one screenshot per press of Z, and the shot is out for a hundred
 * milliseconds or more. In that time the key can be released, the page scrolled or an element
 * clicked — so a frame can land for a press that is already over. A decoded frame is a whole
 * screen of pixels in somebody else's tab: it is shown for the press that asked, or closed.
 */
function frame() {
  const f = { closed: 0, bitmap: { close: () => void f.closed++ } }
  return f
}
function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((r) => (resolve = r))
  return { promise, resolve }
}
const settle = async (): Promise<void> => {
  for (let i = 0; i < 4; i++) await Promise.resolve()
}

describe('the lens frame', () => {
  it('is nothing until the shot lands — no placeholder to flash', async () => {
    const frames = createLensFrames<ReturnType<typeof frame>>()
    const shot = deferred<ReturnType<typeof frame>>()
    frames.request(() => shot.promise, () => undefined)
    expect(frames.state().kind).toBe('pending')
  })

  it('is shown when it lands for the press that asked', async () => {
    const frames = createLensFrames<ReturnType<typeof frame>>()
    const f = frame()
    let painted = 0
    frames.request(async () => f, () => painted++)
    await settle()
    expect(frames.state()).toEqual({ kind: 'shown', frame: f })
    expect(painted).toBe(1)
  })

  it('a frame that lands after Z was released is closed and never shown', async () => {
    const frames = createLensFrames<ReturnType<typeof frame>>()
    const shot = deferred<ReturnType<typeof frame>>()
    const f = frame()
    let painted = 0
    frames.request(() => shot.promise, () => painted++)
    frames.release()
    shot.resolve(f)
    await settle()
    expect(frames.state().kind).toBe('off')
    expect(f.closed).toBe(1)
    expect(painted).toBe(0)
  })

  it('a frame from an earlier press does not replace the newer press', async () => {
    const frames = createLensFrames<ReturnType<typeof frame>>()
    const first = deferred<ReturnType<typeof frame>>()
    const old = frame()
    const fresh = frame()
    frames.request(() => first.promise, () => undefined)
    frames.request(async () => fresh, () => undefined)
    await settle()
    first.resolve(old)
    await settle()
    expect(frames.state()).toEqual({ kind: 'shown', frame: fresh })
    expect(old.closed).toBe(1)
    expect(fresh.closed).toBe(0)
  })

  it('tells the queue it is no longer wanted the moment the key is released', async () => {
    const frames = createLensFrames<ReturnType<typeof frame>>()
    let wanted: () => boolean = () => false
    frames.request((w) => {
      wanted = w
      return new Promise(() => undefined)
    }, () => undefined)
    expect(wanted()).toBe(true)
    frames.release()
    expect(wanted()).toBe(false)
  })

  it('a refused shot is stated, not mimed by an empty circle', async () => {
    const frames = createLensFrames<ReturnType<typeof frame>>()
    frames.request(async () => 'activeTab has lapsed for this tab', () => undefined)
    await settle()
    expect(frames.state().kind).toBe('refused')
  })

  it('closes the bitmap on release — nothing decoded outlives the press', async () => {
    const frames = createLensFrames<ReturnType<typeof frame>>()
    const f = frame()
    frames.request(async () => f, () => undefined)
    await settle()
    frames.release()
    expect(f.closed).toBe(1)
    expect(frames.state().kind).toBe('off')
    frames.release()
    expect(f.closed).toBe(1)
  })

  it('a shot dropped unstarted leaves the lens off', async () => {
    const frames = createLensFrames<ReturnType<typeof frame>>()
    frames.request(async () => null, () => undefined)
    await settle()
    expect(frames.state().kind).toBe('off')
  })
})
