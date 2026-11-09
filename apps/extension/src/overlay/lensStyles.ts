import { WASHES } from '../ui/tokens'

/**
 * The lens (`loupe.ts`): a still of the tab bitmap at 4× with no interpolation — a smoothed
 * magnifier invents pixel boundaries that are not there, which is the one thing a magnifier
 * must not do. The outline of the hovered element and the crosshair are drawn into the
 * canvas, so there is no node here for either.
 *
 * THE INSET WHITE HAIRLINE IS NOT CHROME and does not follow the palette: it separates the
 * magnified PAGE pixels from the accent ring, so it is relative to whatever the designer
 * happens to be magnifying. The drop below it is the palette's warm near-black.
 */
export const LENS_CSS = `
.loupe {
  position: fixed;
  width: 132px;
  height: 132px;
  border-radius: var(--vp-r-full);
  overflow: hidden;
  pointer-events: none;
  box-shadow:
    0 0 0 3px var(--vp-accent),
    inset 0 0 0 1px ${WASHES.loupeInset},
    0 14px 34px -12px ${WASHES.liftLoupe};
}
.loupe canvas {
  display: block;
  width: 132px;
  height: 132px;
  image-rendering: pixelated;
}
/* 1px grid every 4px, i.e. every source pixel at 4x. */
.loupe__grid {
  position: absolute;
  inset: 0;
  background-image:
    repeating-linear-gradient(to right, ${WASHES.loupeGrid} 0 1px, transparent 1px 4px),
    repeating-linear-gradient(to bottom, ${WASHES.loupeGrid} 0 1px, transparent 1px 4px);
}
/* In the lens's place when no frame could be taken. Stated beside the pointer, never mimed
   by an empty circle. */
.loupe__off {
  position: fixed;
  transform: translate(14px, 10px);
  padding: 3px 8px;
  border-radius: var(--vp-r-full);
  background: var(--vp-surface);
  border: 1px solid var(--vp-line);
  color: var(--vp-ink-soft);
  font-family: var(--vp-mono);
  font-size: 11px;
  white-space: nowrap;
  pointer-events: none;
}
`
