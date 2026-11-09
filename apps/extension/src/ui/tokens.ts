/**
 * The palette, lifted verbatim from `docs/mocks/chrome-extension-mock.html`.
 *
 * ONE record, two consumers: the in-page overlay (`overlay/overlayTokens.ts`, which spells
 * them `--vp-*` inside its shadow root) and the side panel (`panel/panelTokens.ts`, which
 * spells them exactly as the mock does). They were two hand-copied palettes and they had
 * already drifted — the overlay's surface was #17151F against the mock's #15131E, which is
 * invisible in isolation and obvious the moment the panel is docked beside the page.
 *
 * `tokens.test.ts` parses the mock's own `:root` block and compares it to this record, so
 * the source of truth stays the approved mock rather than this copy of it.
 *
 * THE CHROME IS PAPER, NOT INK, since 2026-08-26. Every surface below was a near-black until
 * then. What that cost, and what pays for it now, is written where it applies: the accent
 * needed a second shade to survive as text (`pickText`, below), the danger split collapsed,
 * the washes had to divide by what they land on (`WASHES`, below), and the overlay's black
 * contact ring — the trick that made dark chrome read on a white page — became a hard outline
 * and was replaced by a `panel4` border plus a soft lift (`overlay/overlayStyles.ts`).
 */
/**
 * THE PANEL'S OWN SURFACES, and the reason they are not `PALETTE.panel` / `panel2`.
 *
 * The panel's background is white. Taking that to `PALETTE` would have taken the OVERLAY
 * with it, and the overlay is the one surface that must never be white: it renders inside
 * the CUSTOMER'S page (`overlayTokens.ts` maps `--vp-surface` straight off
 * `PALETTE.panel`), where every separator it has — its border, its shadow, its contact ring
 * — is a contrast against the ground, and a #FFFFFF ground has nothing to contrast with the
 * #FFFFFF hero a customer ships. That rule is still enforced below; what changed is that it
 * is now stated about the surface it was always about.
 *
 * The docked panel is a different surface class: its own document, its own edge drawn by
 * Chrome, never composited over anyone's page. It can be white, and now is.
 *
 * BOTH LEVELS GO WHITE TOGETHER. A body at #FFFFFF under cards still at #FDFCFA reads as
 * dirty rather than as raised — on a light ground the raised thing is the LIGHTER one, and
 * there is nothing lighter than white. So elevation is carried by the `--panel-line` border
 * and the shadow that the menu, the modal and the destination card already draw, and
 * `--panel-3` (#EAE7E0) is untouched, so hovers and the keyboard cursor keep their fill.
 *
 * CONTRAST ONLY IMPROVED: every ink in this file was measured against the cream grounds, and
 * white is lighter than both.
 */
export const PANEL_PAPER = {
  panel: '#FFFFFF',
  panel2: '#FFFFFF',
} as const

export const PALETTE = {
  panel: '#F4F2ED',
  panel2: '#FDFCFA',
  panel3: '#EAE7E0',
  panel4: '#8F8779',
  panelInk: '#151310',
  panelSoft: '#5D5850',
  panelLine: '#DCD7CC',
  pick: '#3D7A58',
  pickSoft: 'rgba(61,122,88,.16)',
  /**
   * THE ACCENT AS TEXT, ANYWHERE — and the one token the dark palette never needed.
   *
   * On a dark ground a wash darkens toward the ground, so accent-on-wash keeps its contrast.
   * On a light ground a wash tints TOWARD the accent, so accent-on-wash always loses it, and
   * no alpha tuning fixes that: `--pick` is 4.03:1 on `pick-soft` over a card and 4.12:1 on
   * `--panel-3`, both under AA. #2C5B42 is 7.00:1 on `--panel`, 7.64:1 on `--panel-2` and
   * 5.74:1 on `pick-soft` over `--panel` (its worst ground).
   *
   * NOT the same job as PICK_INK, which is a FILL under white text and stays the brand green.
   */
  pickText: '#2C5B42',
  ok: '#0F766E',
  warn: '#8A5B06',
  /**
   * THE MOCK'S OWN RED, promoted from a literal to a token. It is the one colour here the
   * mock does not spell as a `:root` variable — it writes #C9322A inline in `.rec-dot` and
   * `.devcard.rec` — so `tokens.test.ts`'s pair list cannot pin it against the mock the way
   * it pins the other twelve. It is the same value either way.
   *
   * 4.72:1 against --panel (#F4F2ED) and 5.29:1 under WHITE, so one shade carries both jobs
   * — see DANGER_INK for why that is a property of the light ground, not luck.
   */
  danger: '#C9322A',
} as const

/**
 * The shade used under WHITE TEXT — the Build button, the tag pills, the primary popover
 * action. `--pick` keeps every stroke, dashed edge and wash fill.
 *
 * IT IS NOW THE SAME COLOUR, and the split is kept rather than deleted. It existed because
 * the old pink (#F04C81) was 3.5:1 under white and failed AA at every size used here, so a
 * darker ink shade had to carry the text. Varic's #3D7A58 is 5.1:1 under white and passes AA
 * on its own, so there is nothing left to correct — but the two names still mean different
 * things, and collapsing them would mean re-deriving which call sites needed the darker
 * shade the next time the brand colour moves.
 *
 * IT IS NOT `pickText`. That one is the accent as TEXT on a pale ground; this one is a FILL
 * that white text sits on. Re-pointing this at #2C5B42 would darken the Build button off the
 * brand green for no contrast gain — white on #3D7A58 is already 5.09:1.
 */
export const PICK_INK = '#3D7A58'

/**
 * The red under WHITE TEXT — the `Connect project` button, which is the only solid red
 * surface in the panel.
 *
 * THE SPLIT COLLAPSED WHEN THE PANEL WENT LIGHT, exactly as --pick's already had. On a dark
 * ground "readable as text on the panel" pulls a red LIGHTER and "readable under white text"
 * pulls it DARKER, so two shades were unavoidable: #E5484D was 4.69:1 on #15131E and 3.91:1
 * under white. On a pale ground both requirements pull the same way, and one shade satisfies
 * them together — #C9322A is 4.72:1 on --panel and 5.29:1 under white.
 *
 * The constant stays for the reason PICK_INK's does: the two names still mean different
 * things, and deleting one would mean re-deriving which call sites needed it the next time
 * the ground moves. Both ratios computed against the WCAG 2.x relative-luminance formula.
 */
export const DANGER_INK = '#C9322A'

/**
 * rgba() spellings the mock states inline rather than as variables. Kept together so the two
 * surfaces cannot disagree about a scrim.
 *
 * SPLIT BY WHAT THEY LAND ON, and the split is the whole reason half of these are still
 * rgba(). A wash over the CUSTOMER'S PAGE has no known ground — it lands on white, on a black
 * hero, on a photograph — so it must stay translucent and be read as a tint of whatever is
 * behind it. A wash over OUR OWN CHROME has exactly one ground we control, so it is spelled
 * as the composite hex: a solid fill cannot be double-stacked by accident (a hover that
 * repeats its card's own wash vanished, `panelChromeStyles.ts`), and the contrast of the text
 * on top is a number rather than a guess.
 */
export const WASHES = {
  /* ── Over the customer's page: translucent, because the ground is theirs ── */
  /** #sel's spread shadow — the page behind the selection, dimmed. STAYS DARK on a light
   *  panel: dimming is what a scrim does, and a pale scrim over a dark page is glare. */
  scrim: 'rgba(30,26,20,.36)',
  /** #sel's own fill, under the 2px edge. */
  selectFill: 'rgba(61,122,88,.09)',
  /** #rect, the region drag box. */
  regionFill: 'rgba(61,122,88,.13)',
  /** The lens's 1px-per-source-pixel grid. */
  loupeGrid: 'rgba(61,122,88,.22)',
  /** Accent hairlines. .42 was tuned against a near-black ground; over pale chrome it
   *  composites to a whisper, so it is .55 now. */
  accentLine: 'rgba(61,122,88,.55)',
  /** The focus halo — the accent at halo strength. It was `rgba(0,0,0,.55)`, a black ring
   *  from the dark-ground era that reads as a smudge on paper; a ring drawn in a colour
   *  that is in no other part of the ring is two rings. */
  focusHalo: 'rgba(61,122,88,.18)',

  /* ── Lifts. The warm near-black every shadow is cast in — the SAME base as `scrim`, at the
     three strengths the chrome uses. These were hand-written `rgba(30, 26, 20, …)` literals
     inside overlayStyles.ts, in a file that already imported this record: exactly the
     hand-copy drift this module exists to stop, since a palette change would then have to be
     found in three places instead of one. ── */
  liftContact: 'rgba(30,26,20,.10)',
  liftLong: 'rgba(30,26,20,.32)',
  liftLoupe: 'rgba(30,26,20,.45)',
  /** The loupe's inset hairline. NOT from the palette on purpose: it separates the magnified
   *  PAGE pixels from the accent ring, so it is relative to whatever is being magnified. */
  loupeInset: 'rgba(255,255,255,.85)',
  /** The count badge inside a chip, darkening the accent-ink pill it sits on. */
  chipCount: 'rgba(0,0,0,.28)',

  /* ── Over our own chrome: exact hexes, because the composite is known ── */
  okWash: '#E1F0EB',
  warnWash: '#F3EAD1',
  warnLine: '#C9A55E',
  /** #C9322A at the two strengths the "no project" card needs: a fill and a border. */
  dangerWash: '#FAECEA',
  dangerLine: '#DB8580',
} as const

/**
 * THE MARK'S OWN TWO COLOURS, and the only pair in this file that is not the panel's palette.
 *
 * Everything else here is the mock's light chrome. These two are the PRODUCT's identity — the
 * same navy tile and teal glyph the desktop app puts in the dock and the toolbar button puts
 * beside the address bar — and they are deliberately not reconciled with `--pick`. A logo that
 * gets repainted to match the surface it lands on stops being a logo; the panel's green stays
 * the colour of things you can press.
 *
 * FLAT TEAL, NOT THE BRAND GRADIENT. The mark's gradient runs #336F82 -> #32B8B1, and against
 * this navy the dark end is 2.87:1 — under the 3:1 WCAG 1.4.11 sets for a meaningful graphic.
 * Across the ~16px the header slot gives it the gradient is invisible anyway, so it buys
 * nothing and costs legibility. Flat #32B8B1 on #0B2239 is 6.63:1. The gradient survives at
 * 48px and 128px, where there is room to see it — see infra/scripts/gen_extension_icons.py.
 */
export const BRAND = {
  /** The tile. 14.42:1 against the panel's #F4F2ED paper. */
  navy: '#0B2239',
  /** The glyph on that tile. 6.63:1. */
  teal: '#32B8B1',
} as const

/**
 * No webfont, on either surface. The mock loads Fraunces + IBM Plex from Google Fonts; an
 * injected overlay must not, because the host page's CSP is not ours and a blocked font is a
 * layout that changes under the designer mid-pick. The panel is our own origin and COULD
 * bundle the files — it does not, so that the two surfaces are metrically identical and the
 * extension ships no font bytes at all. These stacks are picked to sit close to IBM Plex.
 */
export const FONT_STACK =
  '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", sans-serif'
export const MONO_STACK = 'ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, monospace'
