import { AREA_CSS } from './areaStyles'
import { HOST_RULE } from './overlayTokens'
import { LENS_CSS } from './lensStyles'
import { WASHES } from '../ui/tokens'

/**
 * The overlay's one stylesheet, adopted as a constructable sheet.
 *
 * No `<link>`, no `@import`, no `<style>` tag and no webfont: the host page's CSP is not
 * ours and will block a fetch. Everything inside the shadow root states its own `font`,
 * `line-height`, `color`, `box-sizing` and `margin` — `all: initial` on `:host` stops the
 * page's inheritance at the boundary, but UA defaults still apply inside, so they are stated
 * rather than inherited. §1.3.
 *
 * The z-scale here is PRIVATE (1-90). `:host` carries the maximum z-index and creates one
 * stacking context, so no host page's `z-index: 99999` war can reach inside.
 */
const RESET = `
*, *::before, *::after {
  box-sizing: border-box;
  margin: 0;
  padding: 0;
  font: inherit;
  color: inherit;
  -webkit-font-smoothing: antialiased;
}
.layer {
  position: fixed;
  inset: 0;
  pointer-events: none;
  font-family: var(--vp-font);
  font-size: 13px;
  line-height: 1.5;
  color: var(--vp-ink);
}
[data-layer="hit"] { z-index: 5; }
[data-layer="highlight"] { z-index: 20; }
[data-layer="select"] { z-index: 30; }
[data-layer="measure"] { z-index: 40; }
[data-layer="loupe"] { z-index: 50; }
[data-layer="chrome"] { z-index: 60; }
[data-layer="popover"] { z-index: 70; }
[data-layer="toast"] { z-index: 80; }
/* THE CURTAIN. While a screenshot is being taken the host carries data-shot (pixelService.ts)
   and everything we paint goes to nothing, so no crop and no lens frame has our own chrome in
   it. NOT the hit layer: it paints nothing, and leaving it up means a click during a shot is
   still swallowed instead of reaching the customer's page. opacity, not visibility — a hidden
   element cannot take focus, and a pick's popover is focused in the frame its crop is shot. */
:host([data-shot]) .layer:not([data-layer="hit"]) { opacity: 0; }
`

/**
 * §1.6, and it is the whole separator now that the chrome is paper.
 *
 * THE BORDER IS WHAT SAYS "THIS IS OURS". --vp-line-strong is 3.55:1 against a white page, so
 * a near-white surface still has a visible edge on the whitest hero a customer ships.
 *
 * THE BLACK CONTACT RING IS GONE. `0 0 0 1px rgba(0,0,0,.55)` was the dark-ground trick — a
 * hard 1px of near-black that reads as a shadow when the surface behind it is also dark. On
 * near-white it reads as a second, harder outline outside the real border, which is a boxed
 * look, not a lifted one. What replaces it is a real contact shadow (1px, 10%) plus the same
 * long lift, both in the warm near-black the rest of this palette is built on.
 */
const SURFACE = `
.surface {
  background: var(--vp-surface-2);
  border: 1px solid var(--vp-line-strong);
  box-shadow: 0 1px 2px ${WASHES.liftContact}, 0 24px 48px -16px ${WASHES.liftLong};
  pointer-events: auto;
}
`

const GEOMETRY = `
.hit { position: fixed; inset: 0; pointer-events: auto; cursor: crosshair; background: transparent; }
/* THE POINTER IS NEVER HIDDEN. The loupe that hid it behind its own crosshair is gone; the
   lens that replaced it sits beside the pointer and only while Z is held. */
.box {
  position: fixed;
  border-radius: var(--vp-r-sm);
  pointer-events: none;
  /* No transition on position: a highlight that lags the cursor reads as broken. */
  transition: opacity var(--vp-fast) var(--vp-ease);
}
.box--hover { border: 1.5px dashed var(--vp-accent); background: var(--vp-accent-wash); }
.box--sibling { border: 1px dotted ${WASHES.accentLine}; background: none; }
.box--dim { opacity: 0.35; }
.box--flash { border: 1.5px dashed var(--vp-accent); background: none; }
.box--select {
  border: 2px solid var(--vp-accent);
  background: ${WASHES.selectFill};
  /* The scrim IS the selection box's spread shadow, so it costs no extra node and is
     pointer-events: none by construction — a mis-pick stays one click away. */
  box-shadow: 0 0 0 9999px ${WASHES.scrim};
}
/* The mock's .tag: 10.5px mono in a 5px pill, 3px/8px. --vp-accent-ink rather than
   --vp-accent because it carries white text. */
.chip {
  position: fixed;
  display: inline-flex;
  gap: 6px;
  align-items: center;
  background: var(--vp-accent-ink);
  color: #FFF;
  font-family: var(--vp-mono);
  font-size: 10.5px;
  font-weight: 500;
  line-height: 1.4;
  padding: 3px 8px;
  border-radius: 5px;
  white-space: nowrap;
  pointer-events: none;
}
.chip__testid { opacity: 0.72; }
.chip__count { background: ${WASHES.chipCount}; border-radius: var(--vp-r-sm); padding: 0 5px; }
`

const DOCK = `
.dock {
  position: fixed;
  left: 50%;
  bottom: 20px;
  transform: translateX(-50%);
  display: flex;
  gap: 3px;
  padding: 5px;
  border-radius: var(--vp-r-xl);
}
.dock__btn {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 34px;
  padding: 0 12px;
  border: 1px solid transparent;
  border-radius: var(--vp-r-lg);
  background: transparent;
  color: var(--vp-ink-soft);
  font-family: var(--vp-font);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  transition: color var(--vp-fast) var(--vp-ease), background var(--vp-fast) var(--vp-ease);
}
.dock__btn:hover { color: var(--vp-ink); }
.dock__btn[aria-checked="true"] {
  background: var(--vp-accent-wash);
  border-color: var(--vp-accent-line);
  color: var(--vp-ink);
}
.dock__btn[disabled] { opacity: 0.4; cursor: not-allowed; }
.dock__close {
  width: 28px;
  height: 28px;
  align-self: center;
  border: 0;
  border-radius: var(--vp-r-md);
  background: transparent;
  color: var(--vp-ink-faint);
  cursor: pointer;
}
.dock__close:hover { color: var(--vp-ink); }
/* The puck rules are GONE with the state (2026-08-28): the dock is hidden, not dimmed,
   while nothing is armed — it exists only for marking. The hidden attribute beats the
   .dock rule's own display:flex only with this explicit rule — the same [hidden] trap
   the panel's .bs-wrap carries. */
.dock[hidden] { display: none; }
`

const POPOVER = `
.pop {
  position: fixed;
  width: 286px;
  max-width: calc(100vw - 16px);
  padding: 15px;
  border-radius: var(--vp-r-xl);
  animation: vp-in var(--vp-base) var(--vp-ease);
}
@keyframes vp-in { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: none; } }
.pop__head { display: flex; gap: 12px; align-items: center; margin-bottom: 12px; }
/* The entrance must not replay on drop, and removing animation:none restarts it — so this is
   added once (animation end, or first move) and never taken off. */
.pop--settled { animation: none; }
/* THE DRAG HANDLE (popoverDrag.ts): always visible, bordered like every other control whose
   edge is its only identification, and the ONLY part of the header that drags — the rest is
   ordinary text. touch-action so a touch drag moves the popover instead of scrolling. */
.pop__grip {
  flex: 0 0 auto;
  width: 24px;
  height: 24px;
  margin-left: auto;
  border: 1px solid var(--vp-line-strong);
  border-radius: var(--vp-r-sm);
  background: var(--vp-surface-3);
  color: var(--vp-ink-soft);
  font-size: 14px;
  line-height: 1;
  cursor: grab;
  touch-action: none;
}
.pop__grip:hover, .pop--dragging .pop__grip { color: var(--vp-ink); border-color: var(--vp-accent); }
.pop--dragging .pop__grip { cursor: grabbing; }
.pop__kind {
  background: var(--vp-accent-ink);
  color: #FFF;
  font-family: var(--vp-mono);
  font-size: 11px;
  font-weight: 500;
  letter-spacing: 0.04em;
  padding: 3px 7px;
  border-radius: var(--vp-r-sm);
}
.pop__kind--degraded { background: var(--vp-surface-3); color: var(--vp-ink-soft); }
.pop__sel {
  font-family: var(--vp-mono);
  font-size: 11px;
  color: var(--vp-ink-soft);
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.pop__label {
  display: block;
  font-size: 11px;
  font-weight: 600;
  line-height: 1.4;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--vp-ink-soft);
  margin-bottom: 6px;
}
.pop__body { font-size: 13px; line-height: 1.5; color: var(--vp-ink-soft); }
.pop__body strong { color: var(--vp-ink); font-weight: 500; }
.pop__help { font-size: 12px; line-height: 1.5; color: var(--vp-ink-soft); margin-top: 12px; }
.pop__warn { font-size: 12px; line-height: 1.5; color: var(--vp-warn); margin-top: 8px; }
.pop__foot { display: flex; gap: 8px; margin-top: 14px; }
.pop__block { margin-bottom: 12px; }
.pop__tip { font-size: 12px; line-height: 1.5; color: var(--vp-ink-soft); }
.kbd {
  padding: 0 4px;
  border: 1px solid var(--vp-line);
  border-radius: var(--vp-r-sm);
  background: var(--vp-surface-3);
  font-family: var(--vp-mono);
  font-size: 11px;
}
/* A FIELD IS A CONTROL, so its border is --vp-line-strong; and its fill is --vp-surface, a
   step DOWN from the popover, because on paper it was the identical colour to the surface it
   sits in and a 1.40:1 hairline was the only thing saying an input was there. */
.field {
  width: 100%;
  background: var(--vp-surface);
  border: 1px solid var(--vp-line-strong);
  border-radius: var(--vp-r-lg);
  padding: 8px 11px;
  font-family: var(--vp-mono);
  font-size: 12px;
  line-height: 1.45;
  color: var(--vp-ink);
  resize: none;
}
.field:focus { border-color: var(--vp-accent); outline: none; }
.field--ro { color: var(--vp-ink-soft); max-height: 58px; overflow: hidden; }
`

const CONTROLS = `
.btn {
  flex: 1;
  height: 38px;
  border: 0;
  border-radius: var(--vp-r-lg);
  font-family: var(--vp-font);
  font-size: 12.5px;
  font-weight: 500;
  cursor: pointer;
  transition: filter var(--vp-fast) var(--vp-ease);
}
.btn--primary { background: var(--vp-accent-ink); color: #FFF; }
.btn--primary:hover:not([disabled]) { filter: brightness(1.08); }
.btn--secondary { background: var(--vp-surface-3); color: var(--vp-ink-soft); }
.btn--secondary:hover { color: var(--vp-ink); }
.btn:active:not([disabled]) { transform: translateY(1px); }
.btn[disabled] { background: var(--vp-surface-3); color: var(--vp-ink-faint); cursor: not-allowed; }
.btn--neutral { background: var(--vp-surface-3); color: var(--vp-ink); }
.btn--neutral[aria-pressed="true"] { background: var(--vp-accent-wash); box-shadow: inset 0 0 0 1px var(--vp-accent-line); }
.seg { display: flex; gap: 3px; }
.seg .btn { height: 44px; }
.row { display: flex; gap: 3px; overflow-x: auto; scrollbar-width: none; }
.row::-webkit-scrollbar { display: none; }
.row__btn {
  flex: 0 0 auto;
  height: 32px;
  padding: 0 10px;
  border: 1px solid var(--vp-line-strong);
  border-radius: var(--vp-r-md);
  background: var(--vp-surface-2);
  color: var(--vp-ink-soft);
  font-family: var(--vp-font);
  font-size: 11px;
  font-weight: 500;
  cursor: pointer;
}
.row__btn[aria-pressed="true"] { background: var(--vp-accent-wash); border-color: var(--vp-accent-line); color: var(--vp-ink); }
.row__btn--unset { opacity: 0.7; }
.stepper { display: flex; align-items: center; gap: 10px; height: 44px; }
.stepper__btn {
  width: 28px;
  height: 28px;
  flex: 0 0 auto;
  border: 1px solid var(--vp-line-strong);
  border-radius: var(--vp-r-md);
  background: var(--vp-surface-3);
  color: var(--vp-ink);
  font-size: 14px;
  line-height: 1;
  cursor: pointer;
}
.stepper__btn:hover:not([disabled]) { border-color: var(--vp-accent); }
.stepper__btn[disabled] { opacity: 0.35; cursor: not-allowed; }
.stepper__value {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  font-family: var(--vp-mono);
  font-size: 13px;
  font-variant-numeric: tabular-nums;
}
.stepper__old { color: var(--vp-ink-faint); text-decoration: line-through; }
.stepper__delta {
  background: var(--vp-surface-3);
  color: var(--vp-accent-text);
  font-size: 11px;
  padding: 2px 6px;
  border-radius: var(--vp-r-sm);
}
.scope-chip {
  display: inline-flex;
  gap: 6px;
  align-items: center;
  font-family: var(--vp-mono);
  font-size: 11px;
  background: var(--vp-surface-3);
  color: var(--vp-ink-soft);
  padding: 3px 8px;
  border-radius: var(--vp-r-sm);
}
.link {
  background: none;
  border: 0;
  color: var(--vp-ink-soft);
  font-family: var(--vp-font);
  font-size: 11px;
  text-decoration: underline;
  text-underline-offset: 2px;
  cursor: pointer;
}
.link:hover { color: var(--vp-ink); }
/* IT CLEARS THE BOTTOM CHROME, AND TAKES NO CLICKS. Two separate fixes for one bug.

   At bottom: 22px this overlapped the mode dock (bottom: 20px, 44px tall, so occupying
   20-64px; Draw's toolbar sat there too until it was removed on 2026-10-13) and, being in
   the toast layer above it, it WAS the
   answer to elementFromPoint() at the dock's own centre. An ordinary capture report or
   verdict headline therefore made every dock control — including the disarm X, "leave the
   page alone" — unclickable for the full TOAST_MS, on a customer's page.

   pointer-events: none ALONE IS NOT THE FIX, and shipping only that made a subtler bug: the
   toast still covered the dock opaquely, so a click aimed at the visible toast fell through
   and silently pressed whichever dock control was hidden under it. A designer cannot aim at
   a control they cannot see. So the toast moves clear (64px of chrome + an 8px gap) AND
   keeps pointer-events: none, because it holds no controls and .surface's auto is meant for
   panels that do. Declared after .surface, equal specificity, so source order decides.
   Pinned by overlayChrome.test.ts. */
.toast {
  position: fixed;
  left: 50%;
  bottom: 72px;
  transform: translateX(-50%);
  display: flex;
  gap: 7px;
  align-items: center;
  padding: 10px 16px;
  border-radius: var(--vp-r-lg);
  font-size: 13px;
  pointer-events: none;
}
.toast::before { content: ""; width: 7px; height: 7px; border-radius: 50%; background: var(--vp-accent); }
.sr {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
}
`

/**
 * Focus ring: a 2px accent outline plus an accent halo. The halo was `rgba(0,0,0,.55)`, which
 * on dark chrome read as depth and on paper reads as a black smudge around the control — and
 * a ring drawn in a colour that is in no other part of the ring is two rings. Because
 * everything is inside the shadow root, no host `outline: none !important` can reach it.
 */
const A11Y = `
:where(button, textarea, [tabindex]):focus-visible {
  outline: 2px solid var(--vp-accent);
  outline-offset: 2px;
  box-shadow: 0 0 0 5px ${WASHES.focusHalo};
}
@media (prefers-reduced-motion: reduce) {
  .pop { animation: none; }
  * { transition: none !important; }
}
@media (prefers-contrast: more) {
  .surface { border-color: var(--vp-line-strong); border-width: 1.5px; }
  .box--hover { background: none; }
  :where(button, textarea, [tabindex]):focus-visible { outline-width: 3px; }
}

/* A property with a pending edit. The dot is the only thing telling a designer that the
   padding they nudged a moment ago is still part of this mark while they step margin. */
.row__btn--edited { position: relative; border-color: var(--vp-accent); }
.row__btn--edited::after { content: ''; position: absolute; top: 3px; right: 3px; width: 5px;
  height: 5px; border-radius: 50%; background: var(--vp-accent); }

.pop__input { flex: 1; min-width: 0; font: inherit; font-size: 11.5px; padding: 5px 7px;
  border-radius: 7px; border: 1px solid var(--vp-line-strong); background: transparent;
  color: inherit; }
.pop__input:focus { outline: 2px solid var(--vp-accent); outline-offset: 1px; }
`

export const CSS_TEXT = [
  HOST_RULE,
  RESET,
  SURFACE,
  GEOMETRY,
  LENS_CSS,
  DOCK,
  POPOVER,
  CONTROLS,
  AREA_CSS,
  A11Y,
].join('\n')
