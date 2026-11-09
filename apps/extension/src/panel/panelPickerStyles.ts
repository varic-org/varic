/**
 * The project picker's stylesheet: the dropdown anchored under Connect, and the modal that
 * confirms what it is about to claim.
 *
 * IN ITS OWN FILE, joined into `PANEL_CSS` beside CHROME_CSS and LIST_CSS, because
 * panelChromeStyles.ts crossed the 500-line ceiling `infra/scripts/check_file_size.py`
 * enforces. Split at the domain seam the rulebook asks for: this is one surface with one
 * job, and the chrome file stays about the panel's own frame.
 *
 * IT STILL LEANS ON .bs FROM panelChromeStyles. The menu's container carries
 * `class="bs ps-menu"` so the rows, tags, filter and messages defined there apply unchanged
 * and only the frame is overridden — two lists that looked different in a 352px panel would
 * be two things to trust. That coupling is deliberate and is why this file is joined AFTER
 * the chrome one in panelStyles.ts: several rules here beat their `.bs` counterparts on
 * source order as well as on specificity.
 */
export const PICKER_CSS = `
/* ── The project dropdown, and its confirm modal ─────────────────────────────────────────
   A MENU ANCHORED TO ITS BUTTON. The first cut cloned the branch picker's bottom sheet, and
   that was the wrong borrow: a sheet is what a list needs when it is long enough to want the
   full width and a search — a repo has thousands of branches. An account has a handful of
   projects, so this drops from the Connect control the way a web dropdown does.

   THE SECOND CUT STRIPPED THE CHROME. It still carried a title, a close ✕ and a line naming
   the origin, all inherited from being a sheet, and it read as a panel that happened to be
   anchored rather than as a menu. A dropdown is a list of choices: no heading, no ✕ (it closes
   on an outside press, on Escape, or on the control that opened it), and the origin moved to
   the confirm modal, which is the moment it actually matters.

   IT STILL REUSES .bs's INSIDES — the container keeps class="bs ps-menu" so the rows, tags,
   filter and messages below stay one set of rules. Only the frame is overridden. */

/* The layer, which is the whole viewport so an outside press can be caught — but it does NOT
   lay the menu out; projectSheet.ts positions it from the button's own rect. */
.ps-wrap { position: fixed; inset: 0; z-index: 30; }
.ps-wrap[hidden] { display: none; }
/* TRANSPARENT ON PURPOSE. A dim would claim the panel behind is unavailable, and for a menu
   that is false. The modal below gets a real scrim, because for IT that is true. */
.ps-catch { position: absolute; inset: 0; }

/* .bs.ps-menu rather than .ps-menu so these beat .bs's own declarations. Tight padding, small
   radius, a menu's shadow — the whole difference between a dropdown and a floating card. */
.bs.ps-menu { position: absolute; width: 254px; max-height: 62%; border-radius: 9px;
  border: 1px solid var(--panel-line); padding: 7px;
  box-shadow: 0 8px 22px var(--scrim), 0 1px 3px var(--scrim); }
.ps-menu .bs-rows { margin-top: 0; }

/* THE ONE CONTROL THAT LEAVES. Above the filter and OUTSIDE the listbox on purpose: as an
   option it would be the top match whenever the filter matched nothing, and type-then-Enter
   would open a browser tab the designer cannot undo. */
.ps-new { display: flex; align-items: center; gap: 8px; width: 100%; text-align: left;
  background: none; border: none; border-radius: 6px; padding: 8px; margin: 0 0 9px;
  font: 500 12px var(--font); color: var(--panel-ink); cursor: pointer; }
.ps-new:hover { background: var(--panel-3); }
.ps-new:focus-visible { outline: 2px solid var(--pick); outline-offset: -2px; }
.ps-plus { font-size: 13px; line-height: 1; color: var(--panel-soft); flex: none; }
.ps-out { margin-left: auto; font-size: 10px; color: var(--panel-soft); flex: none; }

/* The filter is proportional here, because what is being filtered is prose — and it is a
   quiet field inside a menu, not the widest thing on a sheet. Its own border is what separates
   "leave" from "pick", so the menu needs no divider of its own above or below it. */
.ps-menu .bs-f { border-radius: 6px; padding: 7px 9px; font: 400 11.5px var(--font);
  background: var(--panel); margin-bottom: 9px; }
.ps-menu .bs-f::placeholder { font-family: var(--font); }

/* ROWS ARE SEPARATED BY A LINE, NOT BY A FILL, and that fixed a real problem rather than a
   taste one. The keyboard cursor lands on the top match the moment the menu
   opens, and the cursor used to be a --panel-3 block, so the first project was always
   sitting in a grey box that read as a permanent background rather than as "the arrow keys
   are here". A hairline between rows separates them without painting anything.

   NO RADIUS AND FULL-BLEED PADDING, so the rules meet the menu's edges and read as one list
   instead of a stack of chips. */
.ps-menu .bp-row { flex-direction: column; align-items: flex-start; gap: 3px;
  border-radius: 0; padding: 9px 8px; background: none;
  border-bottom: 1px solid var(--panel-line); }
.ps-menu .bp-row:last-child { border-bottom: none; }
/* HOVER IS THE ONE FILL LEFT, and it stays: it is transient and it is the only thing telling
   a designer the row under the pointer is pressable. */
.ps-menu .bp-row:hover { background: var(--panel-3); }
/* THE KEYBOARD CURSOR IS A BAR, NOT A BOX. Beats .bs .bp-row[aria-selected] on specificity
   (0,3,1 vs 0,2,1), which is what removes the fill that was there before. An inset shadow
   rather than a real border, so arrowing down cannot shift the text sideways by 2px. */
.bs.ps-menu .bp-row[aria-selected="true"] { background: none;
  box-shadow: inset 2px 0 0 var(--pick); }
.bs.ps-menu .bp-row[aria-selected="true"]:hover { background: var(--panel-3); }
.ps-menu .ps-n { font-family: var(--font); font-size: 12px; line-height: 1.35;
  overflow-wrap: anywhere; }
.ps-menu .bp-tag { border: none; padding: 0; font-size: 9px; }
.ps-menu .bp-msg { margin: 7px 8px; }

/* A ROW THAT CANNOT BE PRESSED. After a 409 that is EVERY row: the claim is on the origin, so
   no project can take it, and a list that still looked pressable would invite a second
   identical failure. */
.ps-menu .bp-row[disabled] { opacity: .45; cursor: not-allowed; }
.ps-menu .bp-row[disabled]:hover { background: none; }

/* THE FAILURE, AND IT DOES NOT DISAPPEAR. A toast was the obvious answer; the panel has none,
   the overlay's lives in the customer's tab, and that module's own header forbids this use
   ("nothing a designer must ACT on ever lives in a toast"). A 409 whose next step is "contact
   support" is the most actionable message in this flow. So it is a block at the top of the
   menu, and the same sentence also goes to #status so it survives the menu closing. AMBER,
   NOT RED: the header line above already spends this screen's red on the same fact. */
.ps-err { margin: 0 0 6px; padding: 8px 9px; border-radius: 7px;
  background: var(--warn-wash); border: 1px solid var(--warn-line);
  color: var(--warn); font-size: 11px; line-height: 1.45; }
.ps-err p { margin: 0 0 5px; }
.ps-err p:last-child { margin: 0; }
.ps-err button { margin-top: 7px; padding: 5px 10px; border-radius: 6px; cursor: pointer;
  font: 600 11px var(--font); background: transparent;
  border: 1px solid var(--warn-line); color: var(--warn); }
.ps-err button:hover { background: var(--panel-2); color: var(--panel-ink); }
.ps-err button:focus-visible { outline: 2px solid var(--warn); outline-offset: 2px; }

/* ── The confirm modal ───────────────────────────────────────────────────────────────────
   A REAL MODAL. It lived inside the menu for one build, where it inherited the menu's 250px
   width and its anchoring — so the most consequential sentence in
   the flow was rendered in the narrowest box on screen, hanging off a button, exactly where a
   row had been a moment earlier. Centred, over a scrim, it is a question rather than another
   thing in a list. The scrim is honest here in a way it never was for the menu: while this is
   up there genuinely is nothing else to do. */
.ps-scrim { position: absolute; inset: 0; background: var(--scrim); }
/* NEARLY THE PANEL'S FULL WIDTH, and sized off it rather than pinned to a number: 352px is
   what a docked Chrome panel gives, and a fixed px width would be wrong the day that is not
   the only width this ships at. It leaves a 14px gutter each side so the scrim still reads
   as a layer underneath rather than as a border.

   IT IS THE BIGGEST SURFACE IN THE PANEL ON PURPOSE. It is the only irreversible act in this
   flow, it now carries an editable field the designer may need to retype a domain into, and
   it is deliberately large — a dialog that has to be squinted at is one people confirm
   without reading. */
.ps-modal { position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%);
  width: calc(100% - 28px); max-width: 340px; background: var(--panel-2);
  border: 1px solid var(--panel-line); border-radius: 13px; padding: 19px 19px 17px;
  box-shadow: 0 20px 46px var(--scrim); }
.ps-modal-t { margin: 0 0 10px; font: 600 14px var(--font); color: var(--panel-ink); }
.ps-cf-q { margin: 0 0 5px; font-size: 12.5px; line-height: 1.5; color: var(--panel-ink); }
.ps-cf-q b { font-weight: 600; overflow-wrap: anywhere; }
/* The repo, when there is one — two projects may share a name and this is the only thing that
   tells them apart, the same reason the row carries it. */
.ps-cf-r { margin: 0 0 14px; font: 400 10.5px var(--mono); letter-spacing: .04em;
  text-transform: uppercase; color: var(--panel-soft); }
/* WHAT CANNOT BE TAKEN BACK, in the panel's own note type. */
/* THE ORIGIN, EDITABLE. Mono because it is a URL, full width because a wildcard pattern is
   longer than the host it replaces, and it is the widest thing in the modal on purpose: it
   is the one thing here that changes what gets written. */
.ps-cf-l { display: block; margin: 2px 0 6px; font: 600 10.5px var(--font); letter-spacing: .04em;
  text-transform: uppercase; color: var(--panel-soft); }
.ps-cf-in { width: 100%; background: var(--panel); border: 1px solid var(--panel-line);
  border-radius: 7px; padding: 10px 11px; color: var(--panel-ink); font: 400 12px var(--mono); }
.ps-cf-in:focus-visible { outline: 2px solid var(--pick); outline-offset: 1px;
  border-color: var(--pick); }
.ps-cf-hint { margin: 8px 0 14px; font-size: 11px; line-height: 1.55; color: var(--panel-soft); }
.ps-cf-hint code { font-family: var(--mono); font-size: 10.5px; background: var(--panel-3);
  border-radius: 4px; padding: 1px 4px; }
.ps-cf-n { margin: 0 0 16px; font-size: 11.5px; line-height: 1.5; color: var(--panel-soft); }
.ps-cf-row { display: flex; gap: 9px; justify-content: flex-end; }
.ps-cf-no, .ps-cf-go { padding: 9px 17px; border-radius: 8px; cursor: pointer;
  font: 600 12px var(--font); }
/* Cancel is the quiet one and it is FIRST in the DOM, so Tab reaches the safe control before
   the deliberate one. */
.ps-cf-no { background: transparent; border: 1px solid var(--panel-line); color: var(--panel-soft); }
.ps-cf-no:hover { background: var(--panel-3); color: var(--panel-ink); }
.ps-cf-go { background: var(--pick-ink); border: 1px solid var(--pick-ink); color: #fff; }
.ps-cf-go:hover { filter: brightness(1.06); }
.ps-cf-no:focus-visible, .ps-cf-go:focus-visible { outline: 2px solid var(--pick); outline-offset: 2px; }
`
