import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { MARK } from '../panelIcons'
import { SHELL_HTML } from '../panelShell'
import { BRAND } from '../../ui/tokens'

const REPO_ROOT = join(dirname(dirname(dirname(dirname(fileURLToPath(import.meta.url))))), '..', '..')
const VECTOR = join(REPO_ROOT, 'packages/ui/src/assets/brand/varic-mark.svg')

/** The single evenodd path out of a one-path SVG. */
function pathData(svg: string): string {
  const d = / d="([^"]+)"/.exec(svg)
  expect(d, 'no path data found').not.toBeNull()
  return (d as RegExpExecArray)[1]
}

/**
 * THE MARK IS A COPY OF A FILE, so the copy is checked rather than trusted.
 *
 * `ui/tokens.ts` exists because a hex copied into a stylesheet drifts silently — the overlay
 * sat on #17151F while the mock said #15131E, undetected until someone put the two surfaces
 * side by side. A 4KB path copied into a bundle is the same defect with more characters: the
 * brand moves, the vector is updated, and the panel keeps drawing last year's logo with
 * nothing anywhere going red.
 *
 * The extension cannot import the vector — it is a standalone package, deliberately not an
 * npm workspace member (see its package.json), so `packages/ui` is not on its module graph and
 * esbuild cannot reach across to it. Inlining the path and asserting the inline copy is what
 * that buys, and this test is the price.
 */
describe('the header mark is the brand vector', () => {
  it('carries the vector path, character for character', () => {
    expect(pathData(MARK)).toBe(pathData(readFileSync(VECTOR, 'utf8')))
  })

  /**
   * FILL, NOT `currentColor`. Every other glyph in panelIcons.ts inherits the color of the
   * control it sits in — that is how a pressed mode button tints its icon. The mark must not:
   * it sits on its own indigo tile and is the one thing in the panel that is never restyled by
   * its surroundings.
   */
  it('paints itself white on the brand tile rather than inheriting', () => {
    expect(BRAND.mark).toBe('#FFFFFF')
    expect(MARK).toContain(`fill="${BRAND.mark}"`)
    expect(MARK).not.toContain('currentColor')
  })

  /**
   * The regression this whole change exists to close. The slot held
   * `<circle cx="12" cy="12" r="4" stroke="#fff">` — a placeholder that shipped for months in
   * the first thing a customer looks at. A ring is what an unfinished logo looks like, so a
   * ring is what this refuses.
   */
  it('is not a placeholder ring', () => {
    expect(MARK).not.toContain('<circle')
    expect(MARK).toContain('fill-rule="evenodd"')
  })

  it('is actually in the header, before the name', () => {
    expect(SHELL_HTML).toContain(MARK)
    expect(SHELL_HTML.indexOf(MARK)).toBeLessThan(SHELL_HTML.indexOf('Varic Pointer'))
  })
})
