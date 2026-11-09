/**
 * The scrolling middle: the section labels, the empty state and the change rows. Same four
 * substitutions as panelChromeStyles.ts and no others.
 *
 * THE DEVTOOLS CARD IS GONE FROM HERE (2026-08-26). It was the mock's `.devcard` — a heading,
 * a paragraph and two buttons, ~140px of a 352px column — and it is now the fifth button in
 * the mode row. What survives is the FOUR SHAPES below — `.dc-h` / `.dc-p` / `.dc-row` / `.dc-btn`,
 * because `siteNotice.ts` builds the destination card out of them; deleting them with their
 * original owner would have taken #dest's Connect control with it.
 */
export const LIST_CSS = `
.dc-h { display: flex; align-items: center; gap: 8px; font-size: 12.5px; font-weight: 600; margin-bottom: 5px; }
/* FOUR shapes, not three. This went with the DevTools card on 2026-08-26, but siteNotice.ts's
   body() still renders p class="dc-p" for the moved-site card — so that paragraph fell back to
   UA p margins inside a card built entirely of explicit ones. Deleted rules and the markup
   that claims them have to go in the same commit; the class name outliving its rule is
   invisible at runtime, which is why a test pins BOTH halves now. */
.dc-p { margin: 0 0 10px; font-size: 11.5px; line-height: 1.5; color: var(--panel-soft); }
.dc-row { display: flex; gap: 7px; }
.dc-btn { flex: 1; border: none; border-radius: 8px; padding: 8px; font: 500 12px var(--font); cursor: pointer; background: var(--panel-3); color: var(--panel-ink); }
.dc-btn.go { background: var(--pick-ink); color: #fff; }
/* --panel-4, like .modes button and .seebuild: a control with no fill is identified by its
   border alone, and --panel-line is 1.28:1 on --panel — a hairline for a card, invisible as
   the outline of a thing you are meant to press. */
.dc-btn.quiet { background: none; color: var(--panel-soft); border: 1px solid var(--panel-4); }
/* THERE IS NO LOUD TONE IN HERE ANY MORE. A third tone lived here until 2026-08-26: a solid
   --danger-ink slab at Build's size, justified by "a designer whose site has no project
   cannot do anything else from this panel" — which is false. They can mark the page up, the
   marks are kept, and Build re-checks the origin. The only thing it outweighed was Build.
   Its one caller was the #dest card, which now asks for .quiet and is sized down by a rule
   scoped to that card in panelChromeStyles.ts. */
.dc-btn:disabled { opacity: .45; cursor: not-allowed; }
.dc-btn:focus-visible { outline: 2px solid var(--pick); outline-offset: 2px; }
/* THE PULSE OUTLIVED THE DOT IT WAS WRITTEN FOR. The pulsing red dot was the DevTools card's
   "a baseline is being held" mark, and it went with the card on 2026-08-26; these keyframes
   stay, because .st-pill .live below animates a resolving session with them. Deleting the two
   together would have stopped that pill dead with nothing failing. */
@keyframes pulse2 { 0%, 100% { opacity: 1 } 50% { opacity: .35 } }

.listwrap { flex: 1; overflow-y: auto; padding: 14px 17px; }
.listwrap::-webkit-scrollbar { width: 8px; }
.listwrap::-webkit-scrollbar-thumb { background: var(--panel-3); border-radius: 8px; }

.secl { font-family: var(--mono); font-size: 10px; letter-spacing: .09em; text-transform: uppercase; color: var(--panel-soft); display: flex; align-items: center; gap: 8px; margin: 0 0 10px; }
.secl::after { content: ""; flex: 1; height: 1px; background: var(--panel-line); }

.empty { text-align: center; padding: 44px 10px; color: var(--panel-soft); }
/* --panel-4 (3.18:1 on --panel), NOT --panel-line (1.28:1). This border is the empty state's
   ONLY shape — there is no fill and no icon behind it — so a hairline colour meant for
   dividing two filled areas makes the whole thing vanish. The same commit's own comments
   call --panel-line invisible on --panel; it is right for a divider and wrong for a figure. */
.empty .big { width: 42px; height: 42px; margin: 0 auto 13px; border-radius: 11px; border: 1.5px dashed var(--panel-4); display: grid; place-items: center; }
.empty p { font-size: 12.5px; line-height: 1.6; margin: 0; }

.item { display: flex; gap: 11px; padding: 11px; border-radius: 10px; background: var(--panel-2); border: 1px solid var(--panel-line); margin-bottom: 8px; position: relative; }
.item .thumb { width: 52px; height: 52px; border-radius: 7px; flex: none; display: grid; place-items: center; font-family: var(--mono); font-size: 13px; font-weight: 500; background: var(--panel-3); color: var(--pick-text); }
.item .bd { flex: 1; min-width: 0; }
/* A mark with a screenshot shows it, in the same 36px square the glyph used. Hidden
   overflow on the button plus a covering object-fit on the image is what keeps a 1600px
   crop inside the square instead of spilling across the row. */
.item { flex-wrap: wrap; }
/* position: relative is load-bearing, not tidiness: .item above is itself relative, so
   without it the lost badge below anchors to the whole ROW rather than to this 52px square. */
.item .thumb.shot { padding: 0; border: 1px solid var(--panel-line); overflow: hidden; cursor: zoom-in; background: var(--panel-3); display: block; position: relative; }
.item .thumb.shot img { width: 100%; height: 100%; object-fit: cover; display: block; }
.item .thumb.shot.lost { cursor: default; }
/* It spelled its own amber, #b7791f on #fdf6e9 — a pair that belongs to no palette here and
   read 3.39:1 even on the light ground it was written for. The panel already has one word for
   "worth your attention": --warn on --warn-wash, 4.89:1.

   LAID OVER THE IMAGE, NOT AFTER IT. As a normal-flow block this followed the img, which
   already fills the square's whole 52px content box — so the badge began exactly at the
   overflow: hidden clip edge and was 100% invisible. A mark whose preview could not be kept
   therefore rendered as a blank grey square: "an empty square wondering whether it is still
   loading", which shotViewer.ts's own docstring names as the state this badge exists to
   prevent. inset: 0 also covers the broken img behind it. */
.item .thumb.shot.lost::after { content: '!'; display: grid; place-items: center; position: absolute; inset: 0; font-weight: 700; color: var(--warn); background: var(--warn-wash); }
/* The accordion body. A full flex-basis makes it take its own line under the row it belongs
   to, rather than squeezing the text it is there to be compared against. */
.item .shotPanel { flex-basis: 100%; margin-top: 9px; border-top: 1px solid var(--panel-line); padding-top: 9px; }
.item .shotPanel[hidden] { display: none; }
.item .shotPanel img { display: block; width: 100%; max-height: 240px; object-fit: contain; border-radius: 8px; background: var(--panel-3); }
/* The declarations a mark carries, one per line. This is what makes a mark that changed
   padding AND margin legible before the pull request rather than after it. */
.item .decls { list-style: none; margin: 0 0 9px; padding: 0; display: grid; gap: 4px; }
.item .decls li { font-family: var(--mono); font-size: 11px; color: var(--panel-soft); }
.item .decls:last-child { margin-bottom: 0; }
.item .disc { background: none; border: none; color: var(--panel-soft); cursor: pointer; font-size: 11px; padding: 0 4px; align-self: flex-start; line-height: 1; }
.item .disc:hover { color: var(--pick-text); }
.item .disc[aria-expanded="true"] { transform: rotate(180deg); color: var(--pick-text); }
.item .disc:focus-visible { outline: 2px solid var(--pick); outline-offset: 2px; }

.item .t1 { font-size: 12.5px; font-weight: 500; margin-bottom: 3px; display: flex; align-items: center; gap: 6px; }
.item .t2 { font-family: var(--mono); font-size: 11px; color: var(--panel-soft); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.item .t2 .arrow { color: var(--pick-text); }
.item .t3 { font-size: 11px; color: var(--panel-soft); font-style: italic; margin-top: 4px; line-height: 1.45; }
.item .del { background: none; border: none; color: var(--panel-soft); cursor: pointer; font-size: 14px; padding: 0 2px; align-self: flex-start; line-height: 1; }
.item .del:hover { color: var(--pick-text); }
.item .del:focus-visible { outline: 2px solid var(--pick); outline-offset: 2px; }
.item.qq { border-color: var(--warn-line); }

.st-pill { font-family: var(--mono); font-size: 9.5px; letter-spacing: .05em; text-transform: uppercase; padding: 2px 6px; border-radius: 4px; flex: none; }
/* IN FLIGHT. Accent ink on the accent wash, with a pulsing dot, and the same reduced-motion
   rule the DevTools card's own dot had before it was retired: the dot stays, the pulse goes.
   It was flat grey, identical to 'draft', so the one state where something is actually
   happening looked like the state where nothing is. */
.st-resolving { background: var(--pick-soft); color: var(--pick-text); display: inline-flex; align-items: center; }
.st-pill .live { width: 6px; height: 6px; border-radius: 50%; background: var(--pick); display: inline-block; margin-right: 5px; flex: none; animation: pulse2 1.4s ease-in-out infinite; }
@media (prefers-reduced-motion: reduce) { .st-pill .live { animation: none } }
.st-done { background: var(--ok-wash); color: var(--ok); }
.st-question { background: var(--warn-wash); color: var(--warn); }
.st-note { background: var(--panel-3); color: var(--panel-soft); }

/* ── The per-mark ledger under a session row ─────────────────────────────────
   One line per mark, outcome first (EVIDENCE_THROUGH_PLAN §4). Colours are the panel's
   existing words for these states, at their documented ratios (ui/tokens.ts): --ok and
   --warn are already text colours on their washes; here they sit on the row's --panel-2,
   which is lighter than either wash, so both clear AA with room. The neutral dot is
   --panel-4 (3.18:1 on --panel) — a non-text indicator, held to the 3:1 non-text line. */
/* The summary is now the accordion's DISCLOSURE BUTTON, default closed — five reason
   sentences under every session row pushed the history off a 352px column. Same reset the
   other in-row controls (.sname, .disc) use: no fill, no border, hover says "pressable",
   focus ring for the keyboard. The chevron turns with aria-expanded, exactly like .disc. */
.item .marksum { display: flex; align-items: center; gap: 5px; width: 100%; background: none; border: none; padding: 0; margin: 5px 0 0; font: 600 11px var(--font); color: var(--panel-ink); cursor: pointer; text-align: left; }
.item .marksum:hover { color: var(--pick-text); }
.item .marksum:focus-visible { outline: 2px solid var(--pick); outline-offset: 2px; }
.item .marksum .chev { color: var(--panel-soft); font-size: 10px; line-height: 1; transition: transform .12s; }
.item .marksum[aria-expanded="true"] .chev { transform: rotate(90deg); }
.item .marks { list-style: none; margin: 4px 0 0; padding: 0; display: grid; gap: 3px; }
/* Author display beats the UA's [hidden] rule — the same trap .shotPanel[hidden] and
   .screen[hidden] already document. Without this the closed accordion is open anyway. */
.item .marks[hidden] { display: none; }
.item .marks li { display: flex; align-items: baseline; gap: 6px; font-size: 11px; line-height: 1.45; color: var(--panel-soft); min-width: 0; }
.item .marks .mk-g { flex: none; width: 12px; text-align: center; font-family: var(--mono); font-weight: 700; font-size: 10.5px; }
.item .marks .mk-g.ok { color: var(--ok); }
.item .marks .mk-g.warn { color: var(--warn); }
.item .marks .mk-dot { flex: none; width: 6px; height: 6px; margin: 0 3px; border-radius: 50%; background: var(--panel-4); align-self: center; }
/* The SAME pulse as the row pill's .live dot: pending means the run is still moving. */
.item .marks .mk-dot.live { background: var(--pick); animation: pulse2 1.4s ease-in-out infinite; }
@media (prefers-reduced-motion: reduce) { .item .marks .mk-dot.live { animation: none } }
.item .marks .mk-t { color: var(--panel-ink); flex: none; max-width: 46%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
/* The reason wraps rather than ellipsizing: it is the WHY, and the row exists for it. */
.item .marks .mk-r { font-style: italic; min-width: 0; }
.item .marks .mk-sha { font-family: var(--mono); font-size: 10px; color: var(--pick-text); flex: none; }
/* The on-demand accordion's one line while there is no ledger to draw: loading, the
   failure, or the honest old-backend sentence. Same row metrics as the mark lines. */
.item .marks .mk-note { font-style: italic; }
/* The failed fetch's line is ITSELF the retry (R6): link-shaped, because "press this
   text" is what it means, and the accordion has no room for a second button language. */
.item .marks .mk-retry { background: none; border: none; padding: 0; font: inherit;
  font-style: italic; color: var(--pick-text); cursor: pointer; text-decoration: underline; text-align: left; }
.item .marks .mk-retry:focus-visible { outline: 2px solid var(--pick); outline-offset: 2px; }

.scopetag { font-family: var(--mono); font-size: 9.5px; color: var(--warn); border: 1px solid var(--warn-line); border-radius: 4px; padding: 1px 5px; }
.meastag { font-family: var(--mono); font-size: 9.5px; color: var(--pick-text); border: 1px solid var(--pick-line); border-radius: 4px; padding: 1px 5px; }

/* ── Session rows ────────────────────────────────────────────────────────────
   The panel's record of what has been sent from this tab. Layout only: every colour is a
   token the change rows already use, and the status pills are the SAME four (.st-pill and
   friends, above). A session and a mark are the same kind of thing on screen — something
   that happened, with a state — so they are the same object. */
.item.ses { align-items: center; }
.item.ses .t2 { white-space: normal; }
/* A sent row's whole surface toggles its per-mark accordion (sessionController claims
   it); the cursor is the only styling the claim needs — the buttons inside keep theirs. */
.item.ses.tgl { cursor: pointer; }
/* The name is a control, and looks like one only on hover: a row of underlined links is
   noisier than a list of names, and the row is not primarily a button. */
.sname { background: none; border: none; padding: 0; margin: 0; color: var(--panel-ink);
  font: 500 12.5px var(--font); cursor: text; text-align: left; border-radius: 4px; }
.sname:hover { background: var(--panel-3); box-shadow: 0 0 0 3px var(--panel-3); }
.sname:focus-visible { outline: 2px solid var(--pick); outline-offset: 2px; }
.sname.edit { width: 100%; cursor: text; background: var(--panel); border: 1px solid var(--pick);
  padding: 2px 6px; box-shadow: none; }
.sname.edit:focus { outline: none; }
.seebuild { background: none; border: 1px solid var(--panel-4); border-radius: 7px;
  color: var(--panel-soft); font-size: 12px; line-height: 1; padding: 6px 8px; cursor: pointer;
  align-self: center; flex: none; }
.seebuild:hover { color: var(--pick-text); border-color: var(--pick-line); }
.seebuild:focus-visible { outline: 2px solid var(--pick); outline-offset: 2px; }
/* THE PULL REQUEST IS THE PAYOFF, so it is the loudest thing on a finished row — filled,
   not outlined. The muted-outline treatment is what made the Sessions control invisible
   until someone was told it existed; the same mistake twice would be a choice. */
.seebuild.pr { background: var(--pick-ink); color: #fff; border-color: var(--pick-ink);
  font-family: var(--font); font-weight: 700; font-size: 11px; letter-spacing: .02em;
  padding: 7px 10px; }
.seebuild.pr:hover { background: var(--pick); border-color: var(--pick); color: #fff; }
`
