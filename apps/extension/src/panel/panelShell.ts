import { DEVTOOLS, MARK, PICK, REGION } from './panelIcons'
import { destCard, whereLine } from './siteNotice'
import type { Mode } from '../overlay/modeDock'
import type { SiteState } from './siteNotice'

/** The panel's mode row. The mock's Draw was removed on 2026-10-13, and Measure merged into
 *  Pick the same day: a Shift-click measures, so the row offers Pick and Region. */
export const MODES: { id: string; label: string; icon: string }[] = [
  { id: 'pick', label: 'Pick', icon: PICK },
  { id: 'region', label: 'Region', icon: REGION },
]

/**
 * WHERE THE DEVTOOLS BUTTON SITS: second, right after Pick. The row order is
 * `pick, devtool, region`.
 *
 * It was last, with a 10px gap, so the whitespace could say "this one is not a pointer mode"
 * — it takes no pointer, and it is the only control here that costs the page a freeze.
 * Second place cannot carry that signal positionally: a button
 * with a family on both sides has no family break to sit in. So the gap is gone, and since
 * 2026-08-28 the control shares the row's full press grammar — lit means active, clicking the
 * lit one deactivates, and it can NOT be lit beside an armed picker (one active thing at a
 * time, devPressed below). What sets it apart is only that it takes no pointer.
 */
const DEV_AT = 1

/**
 * WHAT THE STATUS LINE SAYS ONCE A MODE IS ARMED — one sentence per mode, telling the designer
 * what to do with the pointer they have just been given.
 *
 * It sits beside MODES rather than in panel.ts because it is the fourth thing a mode HAS, after
 * its id, its label and its icon; panel.ts is the wiring and owns none of the other three.
 */
export const MODE_HINT: Record<Mode, string> = {
  pick: 'Click an element to change it. Shift-click two to measure the space between.',
  region: "Drag a box around anything the picker can't reach.",
}

/**
 * THE PRE-MOUNT FRAME NAMES NO PROJECT.
 *
 * It used to ship the mock's `fernway / web-app` — a name for a project that does not exist,
 * in the shell and in every state the panel could not answer. It read as fact for the whole
 * first frame, and forever on a tab we could not check. The line now carries the URL of the
 * page in front of it — the project moved into the destination card, which is the only place
 * that names it — and this frame opens on the one thing it can honestly say before the page
 * has said where it is, taken from `siteNotice` rather than spelled twice.
 */
const CHECKING: SiteState = { kind: 'checking' }

/**
 * What clicking a mode button does.
 *
 * Clicking the ARMED mode disarms — the panel is docked and stays open, so unlike the popup
 * it has a visible "nothing is armed" state and needs a way back to it. Pure, and tested,
 * because "which mode is pressed" is the one bit of panel logic that is worth being wrong
 * about: an overlay left armed over a customer's page is a page they cannot click.
 */
export function nextMode(armed: string | null, clicked: string): string | null {
  return armed === clicked ? null : clicked
}

/**
 * What stays armed across a SCREEN change. An overlay armed on the marking surface was
 * still eating the page's clicks from the sessions screen, behind a screen with no mode row
 * on it. Markup should only be active while it is being used.
 *
 * Leaving the marking surface disarms whatever is armed; coming back arms NOTHING — the
 * row starts unpressed and the designer chooses. A mode never outlives the screen it was
 * armed on, and never comes back unasked. Pure, and tested, for the same reason nextMode
 * is: an overlay left armed over a customer's page is a page they cannot click.
 */
export function modeForScreen(screen: 'list' | 'work', armed: string | null): string | null {
  return screen === 'work' ? armed : null
}

/**
 * THE FIFTH BUTTON'S FACE, AND IT NEVER CHANGES ITS NAME.
 *
 * DevTools capture was a card with a paragraph and two buttons until 2026-08-26. It cost ~140px
 * of a 352px column for a feature most sessions never touch, and — worse — the panel took its
 * 107ms baseline on every open (782ms at 6x CPU) so the card could open on `Recording`, freezing
 * a customer's page for a press nobody had made. As a mode-row control it costs 59px it was
 * going to spend on a button anyway, and the baseline is paid only by the designer who asks.
 *
 * The face is `DevTools` idle and recording both: the control is a toggle with the same press
 * grammar as the pickers — lit means active, clicking the lit one deactivates — and a
 * name-stable toggle is what `aria-pressed` is for. `Stop` as a recording face died with the
 * relabel (2026-08-28): deactivating auto-captures whatever is still in the debounce window,
 * so no press is left for a `Stop` face to name. The middle press — `Capture` — went the same
 * day: once the baseline is held, every DevTools edit is captured automatically about a
 * second after the last change (`devtools/autoCapture.ts`).
 *
 * NOT A MODE, but exclusive with the pickers anyway — one active thing at a time. It never
 * takes the pointer, so it is not in `nextMode()` — `data-dev` rather
 * than `data-mode` is what keeps it out of every loop that means "the armable modes" — but a
 * recording and an armed picker can no longer coexist: starting one disarms the picker, and
 * arming a picker stops the recording first (devPressed below).
 */
export function devFace(busy: boolean): string {
  // ONE PENDING FACE FOR BOTH SWEEPS. Deactivating flushes one final capture, which takes
  // the same sweep Start does, so the button has nothing different to say; which sweep it is
  // is the status line's job.
  if (busy) return '<span class="spin q"></span>Reading…'
  return `${DEVTOOLS}DevTools`
}

/**
 * The tooltip, which is where §6.4's supersede semantics live now.
 *
 * The card used to say "Keep tweaking and capture again — it replaces, never stacks" in its
 * body copy, and a mode-row button has no body. The count is deliberately NOT drawn as a badge
 * — it is already in the change rows and on `Build n changes`, and a third copy of it in a
 * 59px button is noise — but it is exactly what makes this sentence land, so it goes here.
 */
export function devHint(recording: boolean, captures: number): string {
  if (!recording) {
    return "Take a baseline of this page's CSS, then edit it in DevTools — changes are captured automatically"
  }
  if (captures === 0) {
    return 'Recording — DevTools edits are captured automatically. Click DevTools again, or any other tool, to finish.'
  }
  return `Recording — ${captures} captured so far, and each one replaces the last. Click DevTools again, or any other tool, to finish.`
}

/**
 * Whether the DevTools control reads PRESSED — and it is simply `recording`, because of the
 * rule that governs this row: ONE ACTIVE THING AT A TIME, in both directions. If DevTools is
 * selected, no other picker may read selected. Starting a recording
 * disarms any armed picker (page-side, in the same `devtools-start` handler, so no second
 * message can race it), and arming a picker while recording STOPS the recording first —
 * flush included — before the arm lands (`devtoolsMode.stopForArm`, and the page's own
 * `stopIfRecording` guard in devtoolsControl.ts).
 *
 * So "recording with a picker armed beside it" is unrepresentable, not merely unpainted.
 * This replaced `devPressed(recording, armed)` and `modeAfterDevPress`, which encoded the
 * round-2 "passive recorder" rule — a recording that ran on beside an armed picker and only
 * ceded `aria-pressed`. Live testing showed why that was wrong: the page floated a mode
 * dock mid-recording, and the row claimed two active tools with one lit.
 */
export function devPressed(recording: boolean): boolean {
  return recording
}

const modeButton = (m: { id: string; label: string; icon: string }): string =>
  `<button id="m-${m.id}" data-mode="${m.id}" aria-pressed="false" disabled>${m.icon}${m.label}</button>`

// NOT `disabled`, unlike the pickers. Those are dark until the panel has read the auth state;
// capturing needs no account (an account is what opens a pull request), and the page it talks
// to is live from the first frame.
const devButton = `<button id="m-dev" data-dev aria-pressed="false" title="${devHint(false, 0)}">${devFace(false)}</button>`

export const MODE_ROW = [
  ...MODES.slice(0, DEV_AT).map(modeButton),
  devButton,
  ...MODES.slice(DEV_AT).map(modeButton),
].join('')

/**
 * The panel's static frame, exactly the mock's `aside.panel` with its classes intact.
 *
 * TWO SCREENS, added 2026-08-24 (EXTENSION_SESSIONS_PLAN §2.1: "the panel opens on a list
 * of sessions"). The mock drew one screen because it had one thing to show; a panel that
 * remembers what it sent has two, and the sessions were unfindable while they lived under
 * the mode row, the branch line and the DevTools card that used to sit beneath it — a
 * designer testing it could not see the list at all in a 352px column. `#workScreen` is
 * the mock, unchanged, class for class.
 *
 * Built as a string rather than written into panel.html so it can be asserted on in a Node
 * test — `vitest.config.ts` runs in the `node` environment, there is no renderer, and a
 * structure that is only checked by looking at it is a structure that drifts. panel.html is
 * a five-line shell that mounts this.
 *
 * THE LOGO'S SLOT IS THE BACK CONTROL'S SLOT, and only one of them is ever in it. The way
 * back to the sessions used to be a `‹ Sessions · 3` chip on the right of the header, which
 * cost the width the project line needs — and the project line is the header's whole job
 * now. On the marking screen the mark becomes a chevron in that same 23px square: same row,
 * same height, no chip. On the sessions screen there is nowhere to go back TO, so the mark
 * is just the mark.
 */
export const SHELL_HTML = `
<div class="ph">
  <span class="mk" id="logo">${MARK}</span>
  <button class="mk bk" id="screenBtn" hidden aria-label="Back to sessions">‹</button>
  <div class="who"><div class="nm">Varic Pointer <span class="ver" id="ver"></span></div><div class="pj" id="project" data-site="checking" aria-live="polite">${whereLine(CHECKING).html}</div></div>
  <button class="auth" id="authBtn">Sign in</button>
</div>
<!-- THE SERVER ROW (R730), full width under the header and outside .ph so it spans the panel. -->
<button class="srv" id="serverBtn" aria-haspopup="dialog"></button>
<div class="screen" id="listScreen" hidden>
  <div class="listwrap" id="sessions"></div>
  <div class="pf">
    <button class="build" id="markBtn">Mark up this page</button>
  </div>
</div>
<div class="screen" id="workScreen">
  <!-- ABOVE THE MODE ROW, because it is the first thing a designer needs to be sure of and
       the last thing they can undo. It carries no copy of its own: panelView.site writes
       every state of it from siteNotice.ts, including this first frame's "checking" — the
       shell must never ship a destination nothing has confirmed. That is what the literal
       'main' in the mock was, and what the packet used to send while the backend honoured
       it over the project's real default branch. -->
  <div class="branch" id="dest" data-state="checking" aria-live="polite">${destCard(CHECKING)}</div>
  <div class="modes" id="modes">${MODE_ROW}</div>
  <div class="listwrap" id="listwrap"></div>
  <div class="pf">
    <div class="pstat" id="status" aria-live="polite">Checking sign-in…</div>
    <button class="build" id="build" disabled>Build</button>
    <button class="reset" id="resetBtn">Clear all changes</button>
  </div>
</div>
<!-- THE BRANCH SHEET'S HOST, and it is OUTSIDE both screens on purpose. It is a modal over
     the whole panel, and it must not be inside #dest: that slot is aria-live, so the list it
     used to hold was read out in full on every open, with focus left behind on the button
     that opened it. Empty and hidden until branchSheet.ts fills it. -->
<div class="bs-wrap" id="sheet" hidden></div>
<!-- THE SERVER SHEET'S HOST (R730), outside both screens for the same reasons as the two above. -->
<div class="bs-wrap" id="serverSheet" hidden></div>
<!-- THE PROJECT DROPDOWN'S HOST. A SECOND host rather than a shared one: the two are
     mutually exclusive by the SiteState union (branch on a connected site, project on an
     unconnected one), so one would provably be safe today — but two modules writing the same
     innerHTML is a bug that stays invisible until the union changes, and a hidden div is
     cheaper than keeping that proof true. OUTSIDE both screens even though it is anchored to
     the header: #project is aria-live, and a list rendered inside it is read out in full on
     every open, with focus left behind on the control that opened it. -->
<div class="ps-wrap" id="psheet" hidden></div>
`
