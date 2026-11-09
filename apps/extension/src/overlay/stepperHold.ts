import { HOLD } from '../capture/stepper'
import type { Modifier } from '../capture/stepper'

/**
 * Hold-to-repeat on a stepper button (§4.6): 400ms before the first repeat, then 60ms
 * between repeats, accelerating to 30ms after a further second of holding.
 *
 * The first step is fired by the button's own click handler, so this deliberately does NOT
 * fire on pointerdown — otherwise every tap steps twice, which is the most common way a
 * hold-to-repeat is wrong.
 */

/** The gap before the NEXT repeat, given how long the button has been held. Pure. */
export function repeatGap(heldMs: number): number {
  if (heldMs < HOLD.delayMs) return HOLD.delayMs
  if (heldMs < HOLD.delayMs + HOLD.accelerateAfterMs) return HOLD.intervalMs
  return HOLD.fastIntervalMs
}

export function holdToRepeat(node: HTMLElement, onRepeat: (modifier: Modifier) => void): void {
  let timer = 0

  const stop = (): void => {
    window.clearTimeout(timer)
    timer = 0
  }

  node.addEventListener('pointerdown', (event) => {
    stop()
    const startedAt = Date.now()
    const modifier: Modifier = event.shiftKey ? 'fine' : event.altKey ? 'coarse' : 'none'
    const tick = (): void => {
      onRepeat(modifier)
      timer = window.setTimeout(tick, repeatGap(Date.now() - startedAt))
    }
    timer = window.setTimeout(tick, HOLD.delayMs)
  })
  for (const type of ['pointerup', 'pointerleave', 'pointercancel', 'blur']) {
    node.addEventListener(type, stop)
  }
}
