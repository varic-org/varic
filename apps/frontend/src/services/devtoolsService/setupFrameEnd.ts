import type { SetupFrame } from './setupTypes'

// Which frames END a setup stream. Pulled out of the reader loop so the node runner can
// execute the real decision: `setupApi.ts` imports axios and cannot be compiled as a leaf.
//
// TWO SHAPES OF REFUSAL. The orchestrator emits `{"kind":"error","detail":…}` for a refused
// cloud capture; an older route writes the bare envelope `{"error": "…"}` with no `kind`.
// Read as an unknown frame the second one fell through the loop and the stream then ended
// as "The connection dropped" — a refusal filed as a network fault, and the one sentence a
// person cannot act on.

export type FrameEnd =
  | { end: 'error'; detail: string }
  | { end: 'done' }
  | { end: 'none' }

export function frameEnd(frame: SetupFrame): FrameEnd {
  if (frame.kind === 'error') return { end: 'error', detail: frame.detail ?? 'Setup stopped.' }
  if (frame.kind === 'done') return { end: 'done' }
  if (frame.kind === undefined && frame.error !== undefined) {
    return { end: 'error', detail: typeof frame.error === 'string' ? frame.error : 'Setup could not start.' }
  }
  return { end: 'none' }
}
