import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { DANGER_INK, PALETTE, PANEL_PAPER, PICK_INK } from '../tokens'

/**
 * The approved mock IS the source of truth for the visual design, so this test reads it
 * rather than restating it. A copied hex in an assertion drifts exactly as silently as a
 * copied hex in a stylesheet — which is how the overlay ended up on #17151F while the mock
 * said #15131E, undetected until the two surfaces were seen side by side.
 */
export const MOCK = join(
  dirname(dirname(dirname(dirname(dirname(dirname(fileURLToPath(import.meta.url))))))),
  'docs/mocks/chrome-extension-mock.html',
)

/** The first `:root{...}` block — the light/default palette every surface is built from. */
export function mockRoot(): Record<string, string> {
  const css = readFileSync(MOCK, 'utf8')
  const block = /:root\{([\s\S]*?)\}/.exec(css)
  expect(block, ':root block not found in the mock').not.toBeNull()
  const out: Record<string, string> = {}
  for (const m of (block as RegExpExecArray)[1].matchAll(/--([a-z0-9-]+)\s*:\s*([^;]+);/g)) {
    out[m[1]] = m[2].trim()
  }
  return out
}

describe('the palette is the mock, verbatim', () => {
  const root = mockRoot()
  const pairs: [string, string][] = [
    // The mock IS the panel's mock, so these two are the panel's own surfaces —
    // white since 2026-09-04. PALETTE still holds the paper the OVERLAY is built from.
    ['panel', PANEL_PAPER.panel],
    ['panel-2', PANEL_PAPER.panel2],
    ['panel-3', PALETTE.panel3],
    ['panel-4', PALETTE.panel4],
    ['panel-ink', PALETTE.panelInk],
    ['panel-soft', PALETTE.panelSoft],
    ['panel-line', PALETTE.panelLine],
    ['pick', PALETTE.pick],
    ['pick-soft', PALETTE.pickSoft],
    ['pick-text', PALETTE.pickText],
    ['ok', PALETTE.ok],
    ['warn', PALETTE.warn],
  ]
  for (const [name, value] of pairs) {
    it(`--${name}`, () => {
      expect(root[name]).toBe(value)
    })
  }

  /**
   * The mock's OTHER variables — --ground, --ink, --frame, --site-* — dress the fake browser
   * window and the fake customer site the mock draws around itself. They are scaffolding for
   * a static demo, not product surface, and nothing in the extension may adopt them: a real
   * extension has Chrome's own chrome and the customer's own page there.
   */
  it('ignores the mock scaffolding tokens, which describe a browser we do not draw', () => {
    expect(root).toHaveProperty('ground')
    expect(root).toHaveProperty('site-bg')
    expect(Object.values(PALETTE)).not.toContain(root['ground'])
    expect(Object.values(PALETTE)).not.toContain(root['site-bg'])
  })

  /**
   * PICK_INK used to be a DARKER shade than --pick, and that was not taste: the old pink
   * (#F04C81) is 3.5:1 under white text and failed AA at every size used here, so anything
   * carrying white text had to use something else.
   *
   * Varic's #5E5CE6 is 5.06:1 under white and needs no correction, so the two are the same
   * colour now. The constant is kept rather than deleted because the two names still mean
   * different things — strokes and washes versus anything under white text — and collapsing
   * them would mean re-deriving which call sites need the darker shade the next time the
   * brand colour moves.
   */
  it('carries white text without a separate darker shade', () => {
    expect(PICK_INK).toBe(PALETTE.pick)
    // The brand colour itself, not a near-miss copied by hand into a second place.
    expect(PICK_INK).toBe('#5E5CE6')
  })
})

/** WCAG 2.x relative luminance, so the ratios written beside these colours are computed. */
export function contrast(a: string, b: string): number {
  const lum = (hex: string): number => {
    const ch = [1, 3, 5].map((i) => {
      const c = parseInt(hex.slice(i, i + 2), 16) / 255
      return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
    })
    return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]
  }
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}

/** An `rgba(r,g,b,a)` wash laid over an opaque hex — the ground a wash's text actually sits on. */
function composite(wash: string, ground: string): string {
  const m = /rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*([\d.]+)\s*\)/.exec(wash)
  expect(m, `not an rgba() wash: ${wash}`).not.toBeNull()
  const a = Number((m as RegExpExecArray)[4])
  const mix = [1, 2, 3].map((i) => {
    const fg = Number((m as RegExpExecArray)[i])
    const bg = parseInt(ground.slice(i * 2 - 1, i * 2 + 1), 16)
    return Math.round(fg * a + bg * (1 - a))
  })
  return '#' + mix.map((v) => v.toString(16).padStart(2, '0')).join('')
}

/**
 * THE TOKEN THE DARK PALETTE DID NOT NEED, and the relationship it exists for.
 *
 * On a dark ground a wash darkens toward the ground, so the accent keeps its contrast on its
 * own wash. On a pale ground the wash tints TOWARD the accent, so it always loses it — --pick
 * is 4.03:1 on --pick-soft over a card — and no alpha fixes that, because lowering the alpha
 * moves the wash toward the paper the accent is already too close to. Hence a second shade.
 *
 * Computed against the composited ground rather than against --panel, because the composite
 * IS what the text sits on: the pill, the chip, the current branch row and the in-flight
 * status pill are every place this token is spent.
 */
describe('the accent as text', () => {
  it('clears AA on its own wash, where --pick does not', () => {
    const ground = composite(PALETTE.pickSoft, PALETTE.panel)
    expect(contrast(PALETTE.pick, ground)).toBeLessThan(4.5)
    expect(contrast(PALETTE.pickText, ground)).toBeGreaterThanOrEqual(4.5)
  })

  it('is not PICK_INK, which is a FILL under white text and stays the brand indigo', () => {
    expect(PICK_INK).not.toBe(PALETTE.pickText)
    expect(contrast(PICK_INK, '#FFFFFF')).toBeGreaterThanOrEqual(4.5)
  })
})

/**
 * THE OVERLAY IS NEVER THE CUSTOMER'S PAGE — narrowed 2026-09-04, from "our chrome" to the
 * one surface the rule was always about.
 *
 * The original read "never paints its surfaces white" over the whole palette, and its stated
 * reason was that every separator in this product is drawn as a contrast against the ground,
 * so a #FFFFFF ground has nothing to contrast with the #FFFFFF hero a customer ships. That is
 * exactly true of the OVERLAY, which is composited into the customer's own document
 * (`overlayTokens.ts` maps `--vp-surface` off `PALETTE.panel`). It was never true of the
 * DOCKED PANEL, which is a separate document with an edge Chrome draws — and that one is
 * white (`PANEL_PAPER`).
 *
 * So the guard now pins the surface it protects, rather than everything that happened to
 * share a token with it.
 */
describe('the overlay is not the page', () => {
  it('never paints the overlay\'s surfaces white', () => {
    // These two are what `overlayTokens.ts` feeds --vp-surface / --vp-surface-2.
    expect(PALETTE.panel).not.toBe('#FFFFFF')
    expect(PALETTE.panel2).not.toBe('#FFFFFF')
  })

  it('and the panel, which is its own document, is allowed to be', () => {
    expect(PANEL_PAPER.panel).toBe('#FFFFFF')
  })
})

/**
 * THE ONE COLOUR THE MOCK DOES NOT NAME. It writes #C9322A inline in `.rec-dot` and
 * `.devcard.rec`, so the pair list above — which reads `:root` — cannot pin it the way it pins
 * the other twelve. What can be pinned is the two contrasts the red has to clear at once.
 * Computed here rather than copied out of the comment beside it: a hand-written ratio drifts
 * exactly as silently as a hand-copied hex, which is what this whole file exists to stop.
 */
describe('the danger red', () => {
  it("is the mock's own red, wherever the mock happens to spell it", () => {
    expect(readFileSync(MOCK, 'utf8')).toContain(PALETTE.danger)
  })

  it('carries text on the panel, and carries white text on itself', () => {
    expect(contrast(PALETTE.danger, PALETTE.panel)).toBeGreaterThanOrEqual(4.5)
    expect(contrast(DANGER_INK, '#FFFFFF')).toBeGreaterThanOrEqual(4.5)
  })

  it('needs no second shade on a pale ground — the two requirements became one', () => {
    // On #15131E they pulled opposite ways: readable ON the panel wanted a LIGHTER red,
    // readable UNDER white wanted a darker one, and #E5484D could only satisfy the first
    // (4.69:1 on the panel, 3.91:1 under white). On paper both pull the same way, so one
    // value satisfies both and --danger-ink is --danger.
    expect(contrast(PALETTE.danger, '#FFFFFF')).toBeGreaterThanOrEqual(4.5)
    expect(DANGER_INK).toBe(PALETTE.danger)
  })

  it('collides with nothing the mock uses for its own scaffolding', () => {
    const root = mockRoot()
    for (const red of [PALETTE.danger, DANGER_INK]) {
      expect(Object.values(root)).not.toContain(red)
    }
  })
})
