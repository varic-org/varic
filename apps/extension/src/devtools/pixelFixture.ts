import type { GeometrySample } from './geometryWitness'
import type { ViewportSample } from './pixelDiff'

/**
 * Fixtures for the two witnesses. TEST FIXTURE ONLY — no entry point reaches this file, so
 * esbuild never emits it (same rule as `capture/fakeDom.ts`).
 *
 * The screenshots are synthesised rather than captured because what is under test is OUR
 * thresholds, not Chrome's PNG encoder: a fixture built from a real screenshot would make
 * every threshold assertion depend on which machine took it.
 */

export function geo(boxes: number[]): GeometrySample {
  return { boxes: Int32Array.from(boxes), count: boxes.length / 4, truncated: false }
}

export interface ShotSpec {
  w?: number
  h?: number
  /** Flat background colour. */
  base?: [number, number, number]
  scroll?: { x: number; y: number }
}

/** A 320×200 sample — what a 1440×900 viewport downscales to. One sample ≈ 4.5 CSS px. */
export function shot(spec: ShotSpec = {}): ViewportSample {
  const w = spec.w ?? 320
  const h = spec.h ?? 200
  const base = spec.base ?? [250, 250, 250]
  const rgb = new Uint8ClampedArray(w * h * 3)
  for (let i = 0; i < w * h; i++) {
    rgb[i * 3] = base[0]
    rgb[i * 3 + 1] = base[1]
    rgb[i * 3 + 2] = base[2]
  }
  return { w, h, rgb, scroll: spec.scroll ?? { x: 0, y: 0 } }
}

/** A copy with a `w × h` block of samples repainted. Coordinates are in SAMPLES, not CSS px. */
export function paint(
  source: ViewportSample,
  block: { x: number; y: number; w: number; h: number },
  color: [number, number, number],
): ViewportSample {
  const rgb = new Uint8ClampedArray(source.rgb)
  for (let y = block.y; y < block.y + block.h; y++) {
    for (let x = block.x; x < block.x + block.w; x++) {
      const o = (y * source.w + x) * 3
      rgb[o] = color[0]
      rgb[o + 1] = color[1]
      rgb[o + 2] = color[2]
    }
  }
  return { ...source, rgb }
}

/**
 * A copy with a deterministic ± wobble on every channel — antialiasing that shifted, a font
 * that finished loading, canvas resampling. Never the same twice in a row, never large.
 */
export function wobble(source: ViewportSample, amount: number): ViewportSample {
  const rgb = new Uint8ClampedArray(source.rgb)
  for (let i = 0; i < rgb.length; i++) rgb[i] = rgb[i] + (i % 2 === 0 ? amount : -amount)
  return { ...source, rgb }
}
