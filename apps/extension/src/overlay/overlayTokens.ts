import { FONT_STACK, MONO_STACK, PALETTE, PICK_INK, WASHES } from '../ui/tokens'

/**
 * The overlay's design tokens, as one CSS string.
 *
 * The VALUES come from `ui/tokens.ts`, which is the mock's palette and is pinned to it by
 * `ui/tokens.test.ts`. They used to be hand-copied here and had already drifted — the
 * overlay's surface was #17151F against the mock's #15131E, invisible on its own and obvious
 * the moment the panel is docked beside it. The NAMES stay `--vp-*` and stay local to the
 * shadow root: Chakra and `@varic/ui` are not available in a content script and must never
 * appear here. CHROME_EXTENSION_CAPTURE_SPEC §2.
 *
 * The overlay is ALWAYS THE SAME CHROME, on any host page, on purpose (§1.6): a tool that
 * adapts to the page disappears into the page, and the one thing this overlay must never be
 * is ambiguous about what is ours and what is theirs.
 *
 * IT USED TO BE DARK, and "dark" was doing that job — on the theory that most of the web is
 * white. It stopped: the separator is now the 1px --vp-line-strong border (3.55:1 against a
 * white page) plus a soft lift, and the black contact ring that bought the old version its
 * edge on white is gone, because on near-white chrome it reads as a hard outline rather than
 * a shadow. `overlayStyles.ts` .surface is where that argument lives now. What is unchanged
 * is that the chrome does not follow the page; only which chrome it is has moved.
 */
export const TOKENS = `
  --vp-surface: ${PALETTE.panel};
  --vp-surface-2: ${PALETTE.panel2};
  --vp-surface-3: ${PALETTE.panel3};
  --vp-line: ${PALETTE.panelLine};
  --vp-line-strong: ${PALETTE.panel4};

  --vp-ink: ${PALETTE.panelInk};
  --vp-ink-soft: ${PALETTE.panelSoft};
  --vp-ink-faint: #6F6885;

  /* --vp-accent: strokes and untexted fills. --vp-accent-ink: anything under white text.
     --vp-accent-text: anything that IS text — the accent is 4.03:1 on its own wash over pale
     chrome, so on this ground a third name is not taste. See PALETTE.pickText. */
  --vp-accent: ${PALETTE.pick};
  --vp-accent-ink: ${PICK_INK};
  --vp-accent-text: ${PALETTE.pickText};
  --vp-accent-wash: ${PALETTE.pickSoft};
  --vp-accent-line: ${WASHES.accentLine};

  /* --vp-warn-wash and --vp-danger were declared here with no consumer in the shadow root at
     all, so nothing would have caught them going stale. The panel owns those states. */
  --vp-ok: ${PALETTE.ok};
  --vp-warn: ${PALETTE.warn};

  /* System stack, never a webfont: the host page's CSP is not ours, and a font that fails
     to load is a layout that changes under the designer mid-pick. */
  --vp-font: ${FONT_STACK};
  --vp-mono: ${MONO_STACK};

  --vp-r-sm: 4px;
  --vp-r-md: 6px;
  --vp-r-lg: 10px;
  /* 12px, the radius the mock gives #pop and the draw toolbar. */
  --vp-r-xl: 12px;
  --vp-r-full: 9999px;

  --vp-fast: 90ms;
  --vp-base: 140ms;
  --vp-ease: cubic-bezier(0.32, 0.72, 0, 1);
`

/**
 * The host element's own declarations, every one `!important`.
 *
 * Shadow encapsulation protects the INSIDE of the shadow root, not the host element itself.
 * `* { display: none !important }` and `[class] { position: static !important }` are both
 * real patterns on real sites, and either one silently takes the whole overlay down. So
 * these eight declarations are stated at the strength that survives them.
 */
export const HOST_RULE = `
:host {
  all: initial !important;
  position: fixed !important;
  inset: 0 !important;
  z-index: 2147483647 !important;
  pointer-events: none !important;
  display: block !important;
  contain: layout style !important;
  /* LIGHT, and it is load-bearing: with this saying dark, the textarea and the number
     steppers inside the popover render their internals for a dark palette, on paper. */
  color-scheme: light !important;
${TOKENS}
}
`
