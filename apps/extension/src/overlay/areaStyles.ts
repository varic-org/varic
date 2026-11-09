import { WASHES } from '../ui/tokens'

/**
 * The stylesheet for measuring and Region. Appended to the one constructable sheet the
 * overlay already adopts — a second sheet would mean a second place for the tokens to drift.
 *
 * Colour discipline is §2's: `--vp-accent` for strokes and washes, `--vp-accent-ink` for
 * anything that CARRIES WHITE TEXT, and `--vp-accent-text` for anything that IS text (the
 * accent is 4.03:1 on its own wash over pale chrome).
 * The white measurement badge is deliberate and §6.3's: it has to read over the darkest hero
 * image a customer ships, and keeping it visually distinct from the accent-filled GAP badge
 * is what stops "how big is this" and "how far apart are these" reading as the same fact.
 */

const HINT = `
.hint {
  position: fixed;
  left: 50%;
  top: 11px;
  transform: translateX(-50%);
  display: inline-flex;
  gap: 8px;
  align-items: center;
  max-width: calc(100vw - 24px);
  padding: 5px 13px;
  border-radius: var(--vp-r-full);
  font-family: var(--vp-mono);
  font-size: 11px;
  color: var(--vp-ink-soft);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.hint__off { color: var(--vp-ink-faint); }
`

const MEASURE = `
.mbox { position: fixed; pointer-events: none; }
.mbox--anchor { border: 1.6px solid var(--vp-accent); border-radius: 2px; }
.mbox--candidate { border: 1.6px dashed var(--vp-accent); border-radius: 2px; }
.mbox--region { border: 2px solid var(--vp-accent); background: ${WASHES.regionFill}; }

/* The measured line between two facing edges: 2px rule, 12px tick caps at both ends. */
.mline { position: fixed; pointer-events: none; background: var(--vp-accent); }
.mline--x { height: 2px; }
.mline--y { width: 2px; }
.mtick { position: fixed; pointer-events: none; background: var(--vp-accent); }
.mtick--x { width: 2px; height: 12px; }
.mtick--y { width: 12px; height: 2px; }

.mbadge {
  position: fixed;
  pointer-events: none;
  display: inline-flex;
  align-items: center;
  height: 20px;
  padding: 0 8px;
  border-radius: var(--vp-r-md);
  font-family: var(--vp-mono);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  transform: translate(-50%, 0);
}
/* White, because it must read over the darkest hero image the customer ships. */
.mbadge--size { background: #FFF; color: #12231D; border: 1px solid rgba(20, 16, 12, 0.14); }
/* Accent-filled, and reserved for the GAP number so the two never read as the same fact. */
.mbadge--gap { background: var(--vp-accent-ink); color: #FFF; }
/* WHITE, not near-black. A dark text partner is what an amber #EFA83C needs; --vp-warn is
   #8A5B06 now, and #2A1D06 on it is 2.80:1 — a fail, not a taste call. White is 5.87:1. */
.mbadge--warn { background: var(--vp-warn); color: #FFF; }
`

/**
 * §7.3: a two-row radio card group ABOVE the text field, not a 30px segment below it. The
 * mock's placement gives the control that decides whether an agent writes code the same
 * weight as everything else on the form; this is the one control on it that is not optional.
 */
const DISPOSITION = `
/* THE OUTER EDGE IS A BOUNDARY, the dividers at .card are not: this group is the one control
   on the form that is not optional, and with no fill of its own its border is all there is to
   say where it starts. --vp-line stays between the rows, where a hairline is the point. */
.cards {
  border: 1px solid var(--vp-line-strong);
  border-radius: var(--vp-r-lg);
  overflow: hidden;
}
.card {
  display: flex;
  gap: 10px;
  align-items: flex-start;
  width: 100%;
  min-height: 48px;
  padding: 8px 12px;
  border: 0;
  border-bottom: 1px solid var(--vp-line);
  background: var(--vp-surface-2);
  text-align: left;
  cursor: pointer;
}
.card:last-child { border-bottom: 0; }
.card[aria-checked="true"] {
  background: var(--vp-accent-wash);
  box-shadow: inset 0 0 0 1.5px var(--vp-accent);
}
.card__dot {
  flex: 0 0 auto;
  width: 14px;
  height: 14px;
  margin-top: 3px;
  border: 1.5px solid var(--vp-ink-faint);
  border-radius: 50%;
}
.card[aria-checked="true"] .card__dot {
  border-color: var(--vp-accent);
  box-shadow: inset 0 0 0 3px var(--vp-accent);
}
.card__title { display: block; font-size: 12.5px; font-weight: 600; color: var(--vp-ink-soft); }
.card[aria-checked="true"] .card__title { color: var(--vp-ink); }
.card__sub { display: block; font-size: 12px; line-height: 1.45; color: var(--vp-ink-soft); }

.facts { display: flex; flex-wrap: wrap; gap: 6px; }
.fact {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 8px;
  border-radius: var(--vp-r-sm);
  font-family: var(--vp-mono);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}
/* A FACT chip is something the browser measured; a DRAWN chip is something a hand produced.
   The agent is told which is which, and so is the designer. */
.fact--measured { background: var(--vp-surface-3); color: var(--vp-ink); }
.fact--drawn { background: var(--vp-accent-wash); color: var(--vp-accent-text); }
.fact--absent { background: var(--vp-surface-2); color: var(--vp-ink-faint); }
.pop__list {
  max-height: 160px;
  overflow-y: auto;
  font-family: var(--vp-mono);
  font-size: 11px;
  line-height: 1.6;
  color: var(--vp-ink-soft);
  word-break: break-all;
}
`

export const AREA_CSS = [HINT, MEASURE, DISPOSITION].join('\n')
