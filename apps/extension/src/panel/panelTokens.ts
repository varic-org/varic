import { BRAND, DANGER_INK, FONT_STACK, MONO_STACK, PALETTE, PANEL_PAPER, PICK_INK, WASHES } from '../ui/tokens'

/**
 * The side panel's `:root`, built from the shared palette rather than hand-copied — see
 * `ui/tokens.ts` for why there is only one copy of these values in the extension.
 *
 * The panel is ALWAYS THE SAME PAPER, on every system theme, exactly as the mock draws it.
 * The mock's `prefers-color-scheme` block re-tints --ground/--ink/--frame, which are the fake
 * browser window it paints around itself; the `aside.panel` inside that window is #F4F5F9 in
 * both schemes.
 *
 * IT USED TO BE #15131E, and the argument for that was "our chrome must never be mistaken for
 * the customer's page". That argument is not gone, it MOVED: the thing that separates our
 * chrome from theirs is now the overlay's --vp-line-strong border plus a soft lift
 * (`overlay/overlayStyles.ts` .surface), not the fact that ours is the dark one. A designer
 * whose site is dark got no separation from a dark panel anyway.
 *
 * What does not change is that it is FIXED. Adapting to the OS theme would mean two grounds
 * for every contrast number in `ui/tokens.ts`, and the one the designer sees would depend on
 * a setting nothing in this extension can read at build time.
 */
export const PANEL_TOKENS = `
:root {
  --panel: ${PANEL_PAPER.panel};
  --panel-2: ${PANEL_PAPER.panel2};
  --panel-3: ${PALETTE.panel3};
  --panel-4: ${PALETTE.panel4};
  --panel-ink: ${PALETTE.panelInk};
  --panel-soft: ${PALETTE.panelSoft};
  --panel-line: ${PALETTE.panelLine};

  --pick: ${PALETTE.pick};
  --pick-soft: ${PALETTE.pickSoft};
  /* Strokes and untexted fills use --pick; anything under white text uses --pick-ink
     (5.09:1); anything that IS text uses --pick-text, because --pick is 4.03:1 on its own
     wash over a card and 4.12:1 on --panel-3. See PALETTE.pickText. */
  --pick-ink: ${PICK_INK};
  --pick-text: ${PALETTE.pickText};
  --pick-line: ${WASHES.accentLine};

  /* THE LOGO'S TILE, and the only brand colour in the panel — see BRAND in ui/tokens.ts for
     why it is deliberately not reconciled with --pick. The mark is the logo; --pick is a control, even where the hues match. */
  --brand-tile: ${BRAND.tile};

  --ok: ${PALETTE.ok};
  --ok-wash: ${WASHES.okWash};
  --warn: ${PALETTE.warn};
  --warn-wash: ${WASHES.warnWash};
  --warn-line: ${WASHES.warnLine};

  /* ONE RED FOR BOTH JOBS on a pale ground: --danger is 4.72:1 on --panel and 5.29:1 under
     white, so --danger-ink is the same value. The split collapsed exactly as --pick's did;
     see DANGER_INK in ui/tokens.ts for why the names still exist. */
  --danger: ${PALETTE.danger};
  --danger-ink: ${DANGER_INK};
  --danger-wash: ${WASHES.dangerWash};
  --danger-line: ${WASHES.dangerLine};

  /* The dim behind a modal — the SAME wash the overlay drops behind its own selection, taken
     from ui/tokens rather than spelled a second time here. The branch sheet is the only thing
     in the panel that covers the panel. */
  --scrim: ${WASHES.scrim};

  --font: ${FONT_STACK};
  --mono: ${MONO_STACK};
  /* LIGHT, and it is load-bearing: with this saying dark, Chrome paints the panel's
     scrollbar tracks and every form control's internals for a dark palette, on paper. */
  color-scheme: light;
}
`
