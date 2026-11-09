/**
 * The lens's one frame, and who owns it. No DOM: `loupe.ts` paints what this holds.
 *
 * One shot per press of Z. The shot is out for a hundred milliseconds or more, and in that
 * time the key can be released, the page scrolled or an element clicked — so a frame can land
 * LATE, for a press that is over. A late frame is closed, never shown: an `ImageBitmap` is a
 * decoded screen, tens of megabytes on a 4K display, in somebody else's tab.
 */

export interface LensFrame {
  bitmap: { close(): void }
}

export type LensState<F> = { kind: 'off' } | { kind: 'pending' } | { kind: 'shown'; frame: F } | { kind: 'refused' }

export interface LensFrames<F> {
  /** Z went down: ask for a frame. `onChange` fires when it lands, shown or refused. */
  request(still: (wanted: () => boolean) => Promise<F | string | null>, onChange: () => void): void
  /** Z up, a scroll, a click: the frame is closed and anything still out will be discarded. */
  release(): void
  state(): LensState<F>
}

export function createLensFrames<F extends LensFrame>(): LensFrames<F> {
  /** Bumped by every press and every release, so a shot that lands late knows it is late. */
  let press = 0
  let state: LensState<F> = { kind: 'off' }

  const release = (): void => {
    press++
    if (state.kind === 'shown') state.frame.bitmap.close()
    state = { kind: 'off' }
  }

  return {
    request(still, onChange) {
      release()
      const mine = ++press
      state = { kind: 'pending' }
      void still(() => mine === press).then((result) => {
        if (mine !== press) {
          if (result !== null && typeof result !== 'string') result.bitmap.close()
          return
        }
        // Dropped unstarted by the queue while still wanted cannot happen; treat it as off.
        if (result === null) state = { kind: 'off' }
        else state = typeof result === 'string' ? { kind: 'refused' } : { kind: 'shown', frame: result }
        onChange()
      })
    },
    release,
    state: () => state,
  }
}
