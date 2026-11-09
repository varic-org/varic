import type { TargetCapture } from '../types/target'

/**
 * The selector an inline edit is filed under across captures.
 *
 * `css_stable` first (id / data-* / aria — the only one meaningful across builds), then `css`,
 * then the xpath. The order matters for supersede semantics: two captures of the same element
 * must produce the same signature, or the second one appends beside the first instead of
 * replacing it and the packet grows a pair of contradictory instructions.
 *
 * An element with none of the three gets `<unidentified>` plus its tag, and that is deliberately
 * NOT an empty string: '' would collapse every unidentifiable element on the page into one
 * signature, and one designer's two separate edits into one entry that supersedes itself.
 */
export function selectorPathOf(capture: TargetCapture): string {
  const s = capture.selectors
  return s.css_stable || s.css || s.xpath || `<unidentified ${capture.identity.tag}>`
}
