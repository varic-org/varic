/**
 * One screenshot at a time, and not too many a second.
 *
 * WHY SERIAL. A shot is hide-the-overlay, photograph, show-the-overlay. Two of them running
 * at once interleave: the first one's "show" lands while the second is still being
 * photographed, and the second picture has our own chrome in it. The lens (Z) and a pick's
 * crop can be asked for within milliseconds of each other, so they queue.
 *
 * WHY A FLOOR. Chrome refuses more than two `captureVisibleTab` calls a second, and the
 * refusal lands on whichever call is third — which would be the pick's crop, the one that is
 * evidence. 600ms between captures, not 500: at exactly 500 three captures can land inside
 * one of Chrome's one-second windows. And it is measured from the moment the capture call is
 * really made (`stamp`), not from when the shot's turn came — the frames waited before a
 * capture are not the same length twice.
 *
 * A shot is DROPPED when its turn comes and nobody wants it any more (`wanted`): the lens
 * after Z is released, the crop of a pick that has since been re-picked or abandoned. Twenty
 * re-picks in a second used to mean twenty-one screenshots and ten seconds of blinking.
 *
 * AND A SHOT THAT HAD TO QUEUE WAITS A BEAT (`settleMs`) before it is believed. In a burst
 * every pick is "the current one" for forty milliseconds; asking again after a beat is what
 * makes a burst cost the first shot and the last, not one per floor. A shot that finds the
 * queue empty — a lone pick, a lone press of Z — is never delayed by it.
 */

export const SHOT_FLOOR_MS = 600
export const SHOT_SETTLE_MS = 150

export interface ShotQueueDeps {
  now(): number
  wait(ms: number): Promise<void>
  floorMs?: number
  settleMs?: number
}

export interface ShotQueue {
  /**
   * `task` calls `stamp()` at the moment it makes the capture call. Resolves to null when
   * the shot was dropped unstarted.
   */
  run<T>(task: (stamp: () => void) => Promise<T>, wanted?: () => boolean): Promise<T | null>
}

export function createShotQueue(deps: ShotQueueDeps): ShotQueue {
  const floor = deps.floorMs ?? SHOT_FLOOR_MS
  let tail: Promise<unknown> = Promise.resolve()
  const settle = deps.settleMs ?? SHOT_SETTLE_MS
  let lastCapture = -Infinity
  let busy = 0
  const stamp = (): void => {
    lastCapture = deps.now()
  }

  return {
    run<T>(task: (stamp: () => void) => Promise<T>, wanted: () => boolean = () => true): Promise<T | null> {
      const queued = busy > 0
      busy++
      const result = tail.then(async () => {
        try {
          if (!wanted()) return null
          const early = Math.max(lastCapture + floor - deps.now(), queued ? settle : 0)
          if (early > 0) {
            await deps.wait(early)
            if (!wanted()) return null
          }
          stamp()
          return await task(stamp)
        } finally {
          busy--
        }
      })
      // A shot that rejects must not take the queue down with it.
      tail = result.catch(() => undefined)
      return result
    },
  }
}
