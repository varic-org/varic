import type { ImageEvidence } from './bitmapSource'

/**
 * How a crop is described to the designer's face, in the popover, before they commit.
 *
 * It matters that this is one function and not a string built at each call site: the fact that
 * an image was or was not taken is the difference between "the agent can see what I mean" and
 * "the agent has my words and a list of selectors", and a designer who is told the wrong one
 * writes the wrong note.
 */
export interface ImageFact {
  text: string
  kind: 'measured' | 'absent'
}

export function imageFact(image: ImageEvidence): ImageFact {
  if (image.available !== true) {
    return { text: image.reason ?? 'no image', kind: 'absent' }
  }
  const kb = Math.max(1, Math.round((image.bytes ?? 0) / 1024))
  return { text: `image ${image.w}×${image.h}, ${kb}KB`, kind: 'measured' }
}
