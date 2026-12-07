/**
 * The panel's frame: header, mode row, branch line, footer, status, dev field.
 *
 * Every rule here is the mock's rule, with four systematic substitutions and no others:
 * `"IBM Plex Sans"` -> `var(--font)`, `"IBM Plex Mono"` -> `var(--mono)` (no webfont ever
 * loads — see ui/tokens.ts), `background:var(--pick);color:#fff` -> `--pick-ink` wherever
 * white text sits on the accent, and `color:var(--pick)` -> `--pick-text` wherever the accent
 * IS the text (4.03:1 on its own wash over a card; see PALETTE.pickText).
 *
 * `.panel` is the BODY here rather than an `<aside>`: in a real extension this page IS the
 * docked panel (`chrome.sidePanel`), so the mock's 352px width and its open/close transition
 * belong to Chrome — the user drags the divider, and the panel is opened by the toolbar
 * action. 352px survives as the min-width, which is what keeps the mode-row buttons on
 * one row and the change rows from wrapping — see the arithmetic on `.modes button`, which
 * is what that width buys and what forced the row to stack in 2026-08.
 */
export const CHROME_CSS = `
* { box-sizing: border-box; }
html, body { height: 100%; }
body.panel {
  margin: 0;
  min-width: 352px;
  background: var(--panel);
  color: var(--panel-ink);
  font-family: var(--font);
  font-size: 13px;
  line-height: 1.5;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  -webkit-font-smoothing: antialiased;
}

.ph { padding: 15px 17px; border-bottom: 1px solid var(--panel-line); display: flex; align-items: center; gap: 10px; }
/* The name and the project line take every pixel the mark and the account button leave, and
   min-width:0 is the whole reason the ellipsis below can ever fire: a flex child's default
   min-width is its content, so without this the project line pushes the header wider instead
   of truncating, and a 352px panel cannot get wider. */
.ph > div { flex: 1; min-width: 0; }
.ph .mk { width: 23px; height: 23px; border-radius: 6px; background: var(--brand-tile); border: 1px solid var(--panel-line); box-sizing: border-box; display: grid; place-items: center; flex: none; }
/* .mk sets display:grid, which BEATS the user-agent's [hidden]{display:none} on
   specificity — so the slot's two occupants would both be on screen without this rule. Same
   trap .screen[hidden] already carries. */
.mk[hidden] { display: none; }
/* The way back to the sessions, in the mark's own square (see panelShell.ts). It reads as a
   control rather than a logo: accent ink on a wash, and the chevron doing the work. The
   ‹ Sessions · 3 chip it replaces cost the header the width the project line needs. */
.mk.bk { background: var(--pick-soft); border: 1px solid var(--pick-line); color: var(--pick-text);
  font: 600 15px var(--font); line-height: 1; padding: 0 0 2px; cursor: pointer; }
.mk.bk:hover { background: var(--pick); color: #fff; }
.mk.bk:focus-visible { outline: 2px solid var(--pick); outline-offset: 2px; }
.ph .nm { font-weight: 600; font-size: 13.5px; letter-spacing: -.01em; white-space: nowrap; }
/* WHICH PAGE IS IN FRONT OF THE DESIGNER — host+path, muted, one row, ellipsised, with the
   untruncated URL in title/aria-label. It named the resolved repository until 2026-08-26;
   that fact now lives in #dest, which is the only place the project is named.
   IT IS THE SAME MUTED INK WHENEVER IT IS A URL. It used to tint by data-site — full ink
   when connected, --warn when not — and that reading does not hold for a route: a URL is a
   URL whatever the lookup says about it. The one state that tints is the one that stops
   being a URL at all, immediately below. */
.ph .pj { font-family: var(--mono); font-size: 10.5px; color: var(--panel-soft); margin-top: 1px;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
/* THE ONE STATE THAT TAKES THE LINE OVER, and the only tint left in this slot. It is not a
   re-tinted URL: a site with no project has nothing worth saying about which page you are on
   (Chrome's address bar says it), and this row is the only element on screen from BOTH
   screens — so it is where the fix has to be reachable from.
   PROPORTIONAL TYPE, NOT --mono. The slot is 352 - 34 padding - 23 mark - 92 account - 20
   gaps = 183px. "Project not connected" is ~99px at 11px sans and ~130px in mono; the
   button is ~57px; 99 + 6 + 57 = 162 fits and the mono spelling does not.
   THE TEXT IS THE PART THAT MAY SHRINK. The span takes min-width:0 and the ellipsis, the
   button is flex:none — so a wider font fallback or a longer account name eats the sentence
   and can never eat the control. */
.branch[hidden] { display: none; }
/* AMBER, NOT RED, AND IT IS THE ONLY COPY. The card that used to sit 12px below is gone —
   an unconnected site blocks nothing (marking works; only Build needs a claimed origin, and
   it re-checks on press), so the state is advisory and --warn is what advisory means in this
   panel. It is also the more legible half: --warn is 5.24:1 on --panel against --danger's
   4.72:1. Red is now spent nowhere on this screen, which is what lets this line be noticed. */
/* CONNECTED IS THE ONE STATE WE ARE SURE OF, so it is the one that goes bright. Every other
   state — checking, unknown, signed out — stays --panel-soft, and the rule a designer learns
   is: bright means we know where this build goes. NOT the accent: on paper --pick clears AA
   as text by 0.05 (4.55:1 on --panel) and --pick-text exists precisely because that margin
   evaporates on any wash — a project line is not the place to spend it. */
.ph .pj[data-site="connected"] { color: var(--panel-ink); }
.ph .pj[data-site="unconnected"] { display: flex; align-items: center; gap: 6px;
  font-family: var(--font); font-size: 11px; color: var(--warn); }
.ph .pj[data-site="unconnected"] span { min-width: 0; overflow: hidden; text-overflow: ellipsis; }
/* OUTLINE, NOT SOLID. Both spellings cost the same width, so the budget above does not pick
   between them; the header does. Every control in this row is an outline on transparent that
   fills in on hover (.auth, .mk.bk), and the card 12px below already carries the solid red
   --danger-ink button as its primary — a second solid red here would read as a second, other
   action. --danger is 4.72:1 on --panel, which passes AA at this size; white text only ever
   arrives with --danger-ink under it — the same value, on this ground. */
.ph .pj .cx { flex: none; border-radius: 6px; padding: 2px 7px; cursor: pointer;
  font: 700 10.5px var(--font); border: 1px solid var(--warn-line); background: transparent;
  color: var(--warn); }
.ph .pj .cx:hover { background: var(--warn-wash); border-color: var(--warn); }
.ph .pj .cx:focus-visible { outline: 2px solid var(--warn); outline-offset: 2px; }
/* The account, and the way in and out. It had NO rule at all until 2026-08-26 — the pair
   that was meant to style it was inside an unterminated docstring in panelStyles.ts — so it
   rendered as a browser-default control in a dark panel, showing a full email address. */
.auth { flex: none; max-width: 92px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  font: 700 11.5px var(--font); padding: 5px 10px; border-radius: 7px;
  border: 1px solid var(--panel-4); background: transparent; color: var(--pick-text); cursor: pointer; }
.auth:hover { background: var(--pick-soft); }
.auth[data-in="1"] { color: var(--panel-soft); font-weight: 600; }
.auth:disabled { opacity: .55; cursor: default; }
.auth:focus-visible { outline: 2px solid var(--pick); outline-offset: 2px; }
/* The build identity, beside the name rather than tucked in a footer nobody scrolls to.
   Quiet by default; a non-production lane is worth noticing, so it gets the accent — the
   difference between UAT and production is which account database a tester is in, and a
   report from the wrong one is unreproducible. */
.ph .ver { font-family: var(--mono); font-size: 9.5px; font-weight: 500; color: var(--panel-soft);
           letter-spacing: .02em; vertical-align: 1px; }
.ph .ver.lane { color: var(--pick-text); }
/* STALE OUTRANKS THE LANE and is the one version state that is actionable, so it stops being
   a label and becomes a control: underlined, focusable, pointer. An unpacked extension never
   updates itself, so this chip is the ONLY thing in the product that can tell a designer
   their build has been superseded — if it reads as decoration it has failed. */
.ph .ver.stale { color: var(--warn); text-decoration: underline; text-underline-offset: 2px;
                 cursor: pointer; }
.ph .ver.stale:focus-visible { outline: 2px solid var(--pick); outline-offset: 2px;
                               border-radius: 3px; }

.modes { display: flex; gap: 4px; padding: 12px 17px 0; }
/* THE BORDER IS THE BUTTON. --panel-2 on --panel is 1.09:1 — on paper the fill says nothing
   at all, so the only thing that says "this is a control" is its edge, and an edge that says
   that has to be seen: --panel-4 is 3.18:1 on --panel where --panel-line is 1.28:1. Every
   other control whose border is its only identification takes the same token. */
/* STACKED, AND THAT IS ARITHMETIC RATHER THAN TASTE. The row took a fifth control on
   2026-08-26 (DevTools capture, which was a ~140px card). At 352px the content box is 318px,
   so five buttons with 4/4/4/10px gaps get 59.2px each; the horizontal shape spent 27px on
   icon + gap + padding before the first letter, leaving 32px for a label — and "Measure" is
   ~42px. The row simply could not hold five side by side. Icon over label spends the width on
   the word and the height on the icon, which the panel has: measured, the button grows 37px ->
   48px and the row 49px -> 60px, against the ~140px of card that went away.
   FLEX 1 1 0, NOT FLEX 1. The shorthand flex:1 leaves the basis at auto, so "Measure" and
   "DevTools" would claim more track than "Pick" and the five would not be equal fifths. And
   min-width:0 is what lets a label ellipsise instead of pushing a 352px panel wider.
   PADDING 2px AND NOT 3px, ON A MEASUREMENT. Measured in Chrome at exactly 352px in the
   system fallback stack, box-sizing:border-box, so the 59.2px track pays for 2px of border
   before any text: "DevTools" is 46.50px, "Measure" 44.05px, and the PENDING label
   "Reading…" is 50.70px — which fitted a 3px-padded 51.00px box by three tenths of a pixel.
   Three tenths is not a margin, it is luck, and the one that would have clipped is the label
   on screen during a 780ms frozen page, where a broken word reads as a crashed tool. 2px
   makes the box 53px and buys "Reading…" 2.3px and "DevTools" 6.5px.
   THE 10px FAMILY GAP WAS THE OTHER WAY TO FIND THE ROOM, and it is deliberately not spent:
   that gap is the entire signal that this fifth control is not a fifth mode. A padding pixel
   is invisible; the gap is the design.
   THREE BUTTONS SINCE 2026-10-13: Draw left the row, and Measure merged into Pick (a
   Shift-click). Everything above was measured with five and is kept as the reason the row is
   stacked; with three on a 4px rhythm the track is 103.3px by the same arithmetic, so every
   fit above only got looser. */
.modes button {
  flex: 1 1 0;
  min-width: 0;
  background: var(--panel-2);
  border: 1px solid var(--panel-4);
  color: var(--panel-soft);
  border-radius: 9px;
  padding: 8px 2px;
  font: 500 10.5px var(--font);
  cursor: pointer;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
}
.modes button[aria-pressed="true"] { background: var(--pick-soft); border-color: var(--pick); color: var(--panel-ink); }
.modes button:disabled { opacity: .45; cursor: not-allowed; }
/* THE BUSY ONE STAYS LIT WHILE ITS NEIGHBOURS DIM. Taking a baseline disables the whole row —
   a second press during a 780ms frozen page would queue a second sweep — but the control that
   is working must not look like the others that are merely unavailable, or the pending state
   reads as "everything died". */
.modes button[aria-busy="true"]:disabled { opacity: 1; cursor: progress; }
.modes button:focus-visible { outline: 2px solid var(--pick); outline-offset: 2px; }
/* NO FAMILY GAP for the DevTools control. It sat last with a 6px margin so the whitespace
   could say "not a pointer mode"; the row order puts it second, between Pick and Region,
   where a gap would only look like a mistake. It shares the row's full press
   grammar — lit means active, clicking the lit one deactivates, one active thing at a time —
   and what sets it apart is only that it takes no pointer. */
.modes svg { width: 14px; height: 14px; flex: none; }

.branch {
  margin: 12px 17px 0;
  display: flex; align-items: center; gap: 9px; flex-wrap: wrap;
  background: var(--panel-2); border: 1px solid var(--panel-line); border-radius: 9px;
  padding: 9px 12px; font-size: 12px; color: var(--panel-soft);
}
/* Its problem states: the same box, turned into a column of head, sentence and controls, in
   the idiom the DevTools card used before it became a mode button — what changes is the
   border, never the geometry, so
   the line does not jump when an answer lands. The card's insides borrow .dc-* from the
   DevTools card rather than growing a second set of names for the same three shapes. */
.branch[data-state="unconnected"], .branch[data-state="moved"] {
  flex-direction: column; align-items: stretch; gap: 0;
  border-color: var(--warn-line); line-height: 1.5; padding: 11px 12px;
}
.branch[data-state="moved"] .dc-h,
.branch[data-state="unconnected"] .dc-h { color: var(--warn); }
/* AMBER, AND THE WHOLE CARD — it was --danger-line + --danger-wash + a --danger heading for
   one day, chasing maximum visibility, and it turned out too tempting: an alarm that loud
   stops the user working.
   RED IS SPENT ONCE PER SCREEN, and the header line above has it: that row is the only
   element visible from BOTH screens, it never scrolls, and it is the signal that was asked
   for and approved. A second full-strength red 12px underneath does not add urgency, it
   splits it — the eye cannot tell which of two identical alarms is the error and which is
   the note, so both read as the error.
   AND THE STATE IS ADVISORY, WHICH IS WHAT --warn MEANS HERE. An unconnected origin stops
   nothing: the page still marks up, the card itself promises the marks are kept, and Build
   re-checks and falls through if the origin has since resolved. Red claims a block that is
   not there. Amber is already this panel's word for "worth your attention, not your stop" —
   .branch[data-state="moved"], .bp-warn, .bp-msg.bad all use it, and it reads at 5.24:1 on
   --panel where --danger reads at 4.72:1.
   THE WASH IS WHAT PAYS FOR THE QUIET BUTTON. The moved card needs none — it turns Build off, so
   the designer arrives at the card by pressing a dead control. Nothing sends anyone here,
   so the surface has to be findable on its own, and a tinted panel is the cheapest way to
   be seen without being pressed. */
.branch[data-state="unconnected"] { background: var(--warn-wash); }
/* THE CONNECT CONTROL, in the card's own quiet idiom: .dc-btn.quiet, un-stretched. .dc-btn
   is flex:1, so the single button in this row would still be a Build-width bar even with
   the fill taken off — the width was half of what made the old one read as the thing to
   press. Amber ink on an amber card, outline-on-transparent filling in on hover, exactly
   like the header's .cx and .auth. Beats .dc-btn.quiet's greys on specificity (0,3,0). */
.branch[data-state="unconnected"] .dc-row { justify-content: flex-start; }
.branch[data-state="unconnected"] .dc-btn { flex: none; padding: 6px 11px; border-radius: 7px;
  font: 600 11.5px var(--font); border-color: var(--warn-line); color: var(--warn); }
/* --panel-2, NOT --warn-wash: the card this button sits in is filled with --warn-wash, and
   the wash is a solid hex now rather than an alpha. Two identical alphas stacked and the
   hover was visible; two identical hexes do not, and the hover disappeared entirely. */
.branch[data-state="unconnected"] .dc-btn:hover { background: var(--panel-2); color: var(--panel-ink); }
.branch[data-state="unconnected"] .dc-btn:focus-visible { outline-color: var(--warn); }
.branch code { font-family: var(--mono); color: var(--panel-ink); background: var(--panel-3); border-radius: 4px; padding: 2px 6px; font-size: 11px; }
/* READS AS THE SENTENCE, NOT AS A LINK — it is styled as prose, not as a link.
   It keeps margin-left:auto so it still sits at the row's end, and it keeps a hover and a
   focus ring — a control that looks like prose still has to behave like a control for anyone
   navigating by keyboard, and the underline arriving on hover is what says it is pressable. */
.branch .ch { margin-left: auto; background: none; border: none; color: var(--panel-soft); font: 400 11px var(--font); cursor: pointer; text-decoration: none; }
.branch .ch:hover { color: var(--panel-ink); text-decoration: underline; text-underline-offset: 2px; }
.branch .ch:focus-visible { outline: 2px solid var(--pick); outline-offset: 2px; }

/* ── The destination card's two branch marks ─────────────────────────────────
   What is left in the card now that the list has moved into a sheet: the chip when the branch
   is not the project default, and the sentence that says so without anything being opened. No
   new colour — --warn is what "worth your attention, not your stop" means everywhere in this
   panel, and --pick is the chosen branch. */
.branch .picked { color: var(--pick-text); background: var(--pick-soft); border: 1px solid var(--pick-line); }
/* THE WARNING PARAGRAPH'S JOB, IN THE CHIP. Off-default is the one state that produces a
   surprising pull request, so it stops wearing the accent and wears --warn instead — the same
   colour the header uses for "this needs your attention". The sentence itself lives in the
   chip's title/aria-label, so nothing is lost for a hover or a screen reader. */
.branch .picked.off { color: var(--warn); background: var(--warn-wash); border-color: var(--warn-line); }
/* THE STATE THAT PRODUCES A SURPRISING PR, and the only reason this line exists: a build
   going somewhere other than the project default must say so without being opened. */
.branch .bp-warn { flex-basis: 100%; margin: 7px 0 0; font-size: 11px; line-height: 1.45; color: var(--warn); }

/* ── The branch sheet ────────────────────────────────────────────────────────
   A MODAL OVER THE PANEL, and the geometry is the argument for it. The list used to sit inside
   the card above behind a 196px scroller — about seven rows of a repo that can have hundreds,
   with no way to search them, in a column 352px wide. The sheet is what buys the filter room to
   exist; being a real dialog is what takes the list out of #dest's aria-live region, which used
   to read every branch out on every open and leave focus behind on the button.
   IT RISES FROM THE BOTTOM because that is where the hand already is in a docked panel, and the
   76% cap is what keeps the header and the destination card on screen above it — the question
   and the answer together, rather than a sheet that replaces the thing it is about. NO NEW
   COLOUR: --scrim is the wash the overlay already dims a page with, --panel-2 is the card's own
   surface, --pick marks the branch this build uses. */
.bs-wrap { position: fixed; inset: 0; z-index: 30; display: flex; align-items: flex-end; }
.bs-wrap[hidden] { display: none; }
.bs-scrim { position: absolute; inset: 0; background: var(--scrim); }
.bs { position: relative; width: 100%; max-height: 76%; display: flex; flex-direction: column;
  background: var(--panel-2); border-top: 1px solid var(--panel-line);
  border-radius: 12px 12px 0 0; padding: 13px 14px 15px; box-shadow: 0 -14px 34px var(--scrim); }
.bs-h { display: flex; align-items: center; gap: 9px; margin-bottom: 9px; }
.bs-t { flex: 1; margin: 0; font: 600 12.5px var(--font); color: var(--panel-ink); }
.bs-x { flex: none; background: none; border: none; color: var(--panel-soft);
  font: 400 13px var(--font); line-height: 1; padding: 4px 7px; border-radius: 6px; cursor: pointer; }
.bs-x:hover { background: var(--panel-3); color: var(--panel-ink); }
.bs-x:focus-visible { outline: 2px solid var(--pick); outline-offset: 2px; }
/* THE ONE THING THIS SURFACE BUYS OVER THE LIST IT REPLACES, so it is the widest thing in it
   and it has focus the moment the sheet opens. Mono, because branch names are mono. */
.bs-f { width: 100%; background: var(--panel); border: 1px solid var(--panel-line); border-radius: 8px;
  padding: 8px 10px; color: var(--panel-ink); font: 400 12px var(--mono); }
.bs-f::placeholder { color: var(--panel-soft); font-family: var(--font); }
.bs-f:focus-visible { outline: 2px solid var(--pick); outline-offset: 1px; border-color: var(--pick); }
.bs-rows { flex: 1; min-height: 0; margin-top: 9px; overflow-y: auto; }
.bs-rows::-webkit-scrollbar { width: 8px; }
.bs-rows::-webkit-scrollbar-thumb { background: var(--panel-3); border-radius: 8px; }
.bs .bp-row { display: flex; align-items: baseline; gap: 7px; width: 100%; text-align: left;
  background: none; border: none; border-radius: 7px; padding: 7px 8px; cursor: pointer;
  color: var(--panel-ink); font: 400 12px var(--font); }
.bs .bp-row:hover { background: var(--panel-3); }
.bs .bp-row:focus-visible { outline: 2px solid var(--pick); outline-offset: -2px; }
/* TWO MARKS THAT MEAN DIFFERENT THINGS, so they are drawn with different properties and can
   both be true of one row: aria-selected is where the ARROW KEYS are (a ring), aria-current is
   the branch THIS BUILD USES (the accent and the ✓). One row is often both. */
.bs .bp-row[aria-selected="true"] { background: var(--panel-3); box-shadow: inset 0 0 0 1px var(--pick-line); }
.bs .bp-row[aria-current="true"] { background: var(--pick-soft); color: var(--pick-text); font-weight: 600; }
.bs .bp-row[aria-current="true"]::after { content: "✓"; margin-left: auto; }
/* THE WHOLE NAME, WRAPPED — never ellipsised. The card above truncates because it has one row
   to spend; a sheet does not, and the demo repo is the proof: sixteen branches that share the
   first 43 characters ellipsised to sixteen identical rows, so the list answered nothing. The
   part that tells them apart is the END of the name, which is exactly the part an ellipsis eats. */
.bs .bp-n { font-family: var(--mono); font-size: 11px; line-height: 1.4; overflow-wrap: anywhere; }
.bs .bp-tag { font-family: var(--mono); font-size: 9px; letter-spacing: .05em; text-transform: uppercase;
  color: var(--panel-soft); border: 1px solid var(--panel-line); border-radius: 4px; padding: 1px 5px; flex: none; }
.bs .bp-msg { margin: 6px 2px 0; font-size: 11px; line-height: 1.45; color: var(--panel-soft); }
/* A LIST WE COULD NOT READ IS NOT AN EMPTY REPO, and the colour says so too: this is the
   panel's "something went wrong" amber, not the red of a site with no project at all. */
.bs .bp-msg.bad { color: var(--warn); }

/* The two screens. Each owns the whole body below the header and scrolls its own middle,
   so switching cannot leave the previous screen's scroll position or footer behind. */
.screen { flex: 1; display: flex; flex-direction: column; min-height: 0; }
.screen[hidden] { display: none; }
.pf { padding: 13px 17px; border-top: 1px solid var(--panel-line); display: flex; flex-direction: column; gap: 9px; }
.build {
  width: 100%; border: none; border-radius: 10px; padding: 12px;
  background: var(--pick-ink); color: #fff;
  font: 600 13.5px var(--font); cursor: pointer;
  display: flex; align-items: center; justify-content: center; gap: 9px;
}
.build:disabled { background: var(--panel-3); color: var(--panel-soft); cursor: not-allowed; }
.build:focus-visible { outline: 2px solid var(--pick); outline-offset: 2px; }
/* The spinner in the Build button, and the rule every pending mark in this panel follows:
   motion is the signal, and reduced-motion keeps the mark while dropping the animation — a
   designer who has turned motion off still has to be able to tell a request in flight from a
   dead button. */
.spin { width: 12px; height: 12px; border-radius: 50%; flex: none; display: inline-block;
  border: 2px solid rgba(255,255,255,.35); border-top-color: #fff; animation: spin1 .8s linear infinite; }
@keyframes spin1 { to { transform: rotate(360deg) } }
@media (prefers-reduced-motion: reduce) { .spin { animation: none; border-top-color: rgba(255,255,255,.9) } }
/* THE SAME SPINNER, ON PAPER. .spin is white-on-accent because it only ever sat inside the
   solid Build button; on the mode row's --panel-2 it is white on near-white and simply is not
   there. This rule beats both .spin rules above on specificity (0,2,0 vs 0,1,0), including
   the reduced-motion one — so motion goes and the accent mark stays. */
.spin.q { width: 14px; height: 14px; border-width: 2px;
  border-color: var(--panel-4); border-top-color: var(--pick); }

.reset { background: none; border: none; color: var(--panel-soft); font: 400 11.5px var(--mono); cursor: pointer; }
/* Same slot, different control: once a session is sent there is nothing to clear, so the
   clear becomes the way BACK to what was sent (EXTENSION_SESSIONS_PLAN §2.3). */
.reset.go { color: var(--pick-text); }
.reset:hover { color: var(--panel-ink); }
.reset:focus-visible { outline: 2px solid var(--pick); outline-offset: 2px; }

/*
 * The mock says everything the panel has to say in a page toast, which a docked panel cannot
 * borrow — the overlay's toast lives in the customer's tab and is gone the moment they look
 * at the panel. So the one line the panel owns sits above the footer buttons, in the mock's
 * own section-label type, and it is where every failure lands (R6: always something on screen).
 */
.pstat { font-family: var(--mono); font-size: 10.5px; line-height: 1.55; color: var(--panel-soft); }
.pstat[data-tone="bad"] { color: var(--warn); }

/*
 * Dev builds only — esbuild strips this branch from a production bundle. It is styled like
 * the rest rather than left as the browser's default controls, because a control that looks
 * pasted on is a control people stop reading.
 */
.devfield { margin: 0 17px 13px; padding-top: 12px; border-top: 1px dashed var(--panel-line); display: none; flex-direction: column; gap: 7px; }
.devfield.on { display: flex; }
.devfield label { font-family: var(--mono); font-size: 10px; letter-spacing: .09em; text-transform: uppercase; color: var(--panel-soft); }
.devfield input {
  width: 100%; background: var(--panel); border: 1px solid var(--panel-4); color: var(--panel-ink);
  border-radius: 8px; padding: 8px 10px; font: 400 11.5px var(--mono);
}
.devfield input:focus { outline: none; border-color: var(--pick); }
.devfield button {
  border: none; border-radius: 8px; padding: 8px; background: var(--panel-3); color: var(--panel-ink);
  font: 500 12px var(--font); cursor: pointer;
}
.devfield button:focus-visible { outline: 2px solid var(--pick); outline-offset: 2px; }
`
