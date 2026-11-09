import { esc, trunc } from './escape'
import { renderLedgerStub, renderMarkList } from './sessionMarks'
import { explain, isSettled, linkFor, newestFirst, outcomeOf } from './sessions'
import type { LedgerNote } from './sessionMarks'
import type { Outcome, PanelSession } from './sessions'

/**
 * The session rows — the panel's record of what has been sent from this tab.
 *
 * A STRING BUILDER over the SAME `.item` the change list uses, and the same `.st-*` pills,
 * with no new palette entries (EXTENSION_SESSIONS_PLAN §3.1). Two reasons, and the second is
 * the load-bearing one: a session row and a mark row are the same kind of object on screen
 * (a thing that happened, with a status), so drawing them differently would be a claim that
 * they are not; and a panel is 318–352px wide, where a second visual language is not a
 * design choice, it is clutter.
 */

/**
 * The four states a row can be in, in the four pills that already exist.
 *
 * `failed` borrows the question pill rather than getting a red one of its own, and that is
 * not a compromise: warn is what "this one needs you" looks like everywhere else in the
 * panel, and a failed build is exactly that — its `failure_reason` is a sentence written for
 * the designer to act on.
 */
const PILLS: Record<Outcome, { cls: string; label: string; live?: true }> = {
  draft: { cls: 'st-note', label: 'draft' },
  // LIVE, AND IT HAS TO LOOK IT. `sent` and `building` were the same flat grey as `draft`,
  // so the one state where something is actually happening — the minutes between pressing
  // Build and a pull request existing — read as the state where nothing is. A pulsing dot
  // is what the panel already uses to say "this is running" (`.rec-dot`, the DevTools
  // recording card), so the vocabulary is borrowed rather than invented.
  sent: { cls: 'st-resolving', label: 'sent', live: true },
  building: { cls: 'st-resolving', label: 'building', live: true },
  delivering: { cls: 'st-resolving', label: 'opening pr', live: true },
  // `built`, not `done` — the honest word: the pill is the row's at-a-glance verdict and
  // "built" pairs with "building" the way "done" never did. Same
  // green pill; only the label moved.
  done: { cls: 'st-done', label: 'built' },
  // NOT `done`. A build that changed nothing succeeded as an arc and failed as an errand,
  // and the pill is the only part of a row most people read.
  nothing: { cls: 'st-question', label: 'no changes' },
  'needs-you': { cls: 'st-question', label: 'needs you' },
  failed: { cls: 'st-question', label: 'failed' },
}

function pill(session: PanelSession): string {
  const shape = PILLS[outcomeOf(session)] ?? PILLS.draft
  const dot = shape.live ? '<span class="live"></span>' : ''
  return `<span class="st-pill ${shape.cls}">${dot}${shape.label}</span>`
}

/**
 * The time of day it started, in the designer's own locale.
 *
 * NOT a relative "2 minutes ago": the list does not re-render on a clock, so a relative
 * label would be wrong the moment it stopped being repainted, and wrong quietly.
 */
export function clockTime(iso: string): string {
  const at = new Date(iso)
  if (Number.isNaN(at.getTime())) return ''
  return at.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
}

/** `3 marks · / · /demo.html · 14:02` — what it holds, where, and when. */
export function metaLine(session: PanelSession): string {
  const marks = `${session.marks} mark${session.marks === 1 ? '' : 's'}`
  const time = clockTime(session.created_at)
  return [marks, ...session.pages, time].filter((part) => part !== '').join(' · ')
}

function nameCell(session: PanelSession, renaming: string | null): string {
  if (renaming === session.id) {
    return (
      `<input class="sname edit" data-rename-input="${esc(session.id)}" ` +
      `value="${esc(session.name)}" aria-label="Session name" />`
    )
  }
  return (
    `<button class="sname" data-rename="${esc(session.id)}" ` +
    `title="Rename this session">${esc(trunc(session.name, 30))}</button>`
  )
}

export interface SessionListOptions {
  /** The row whose name is being edited, if any. Repaints are suppressed while it is set. */
  renaming: string | null
  /** Where the Varic app lives for THIS build of the extension (`src/lanes.ts`). */
  appBase: string
  /**
   * The rows whose per-mark accordion is open. Held beside `renaming` in the controller —
   * the list is replaced wholesale on every repaint, so open state kept only in the DOM
   * would slam shut on every 5s poll. Absent means every ledger draws closed.
   */
  openLedgers?: ReadonlySet<string>
  /**
   * What the on-demand ledger fetch has to say per row (sessionController owns it, like
   * `openLedgers`): loading / failed / absent, shown inside the accordion of a sent row
   * whose poll never carried a ledger. Absent map or absent entry means nothing to say.
   */
  ledgerNotes?: ReadonlyMap<string, LedgerNote>
}

export function renderSession(session: PanelSession, opts: SessionListOptions): string {
  // Every sent row gets its ↗ — a LOCAL-plane build's too, since the web hand-off fires
  // `varic://` at the desktop app and `linkFor` keys it by the cloud twin. PR ↗ likewise.
  const link = session.sent_at === '' ? null : linkFor(opts.appBase, session)
  const outcome = outcomeOf(session)
  const said = explain(session)
  const note = said === '' ? '' : `<div class="t3">${esc(trunc(said, 240))}</div>`
  // The per-mark ledger, when the poll carried one (EVIDENCE_THROUGH_PLAN §4): "N of M
  // changed" and one line per mark, so a done build that placed nothing says WHY, mark by
  // mark, instead of wearing a green pill. A sent row WITHOUT one gets the same disclosure
  // and the ledger is fetched when it is opened (sessionController.fetchLedger) — a built
  // row used to render no opener at all, so there was no way to open it and see inside.
  // A draft has nothing to disclose and gets neither.
  const open = opts.openLedgers?.has(session.id) ?? false
  const ledger =
    session.sent_at === ''
      ? ''
      : session.ledger !== undefined
        ? renderMarkList(session.ledger, open)
        : renderLedgerStub(open, opts.ledgerNotes?.get(session.id))
  const wrong = outcome === 'failed' || outcome === 'nothing' || outcome === 'needs-you'
  // `.tgl` marks a sent row with something to open: its whole surface opens the session
  // on the list screen (panel.ts), its disclosure line toggles the ledger in place — the
  // class only buys the pointer cursor that says so.
  const toggles = ledger !== ''
  return (
    `<div class="item ses${wrong ? ' qq' : ''}${toggles ? ' tgl' : ''}" ` +
    `data-session="${esc(session.id)}">` +
    '<div class="bd">' +
    `<div class="t1">${nameCell(session, opts.renaming)}${pill(session)}</div>` +
    `<div class="t2">${esc(metaLine(session))}</div>` +
    note +
    ledger +
    '</div>' +
    // THE PULL REQUEST, when there is one. Before the run link and labelled rather than a
    // glyph: the run is where you go to find out why, the PR is where you go when it
    // worked, and the second is what the designer pressed Build for.
    (session.pr_url
      ? `<button class="seebuild pr" data-open="${esc(session.pr_url)}" ` +
        `title="Open the pull request">PR &#8599;</button>`
      : '') +
    // ONLY WHEN THERE IS SOMEWHERE TO GO. A build that has not been polled yet has no
    // project id, and a link built without one lands on a Workflows tab for nobody's
    // project — worse than no link, because it looks like it worked.
    (link === null
      ? ''
      : `<button class="seebuild" data-open="${esc(link)}" ` +
        `title="Open this build in Varic">&#8599;</button>`) +
    '</div>'
  )
}

/**
 * The ONE session the marking screen shows: the live one, above its own marks.
 *
 * The earlier ones are NOT here any more. They were, until a designer testing this could
 * not find the list at all — in a 352px column the rows sat below the mode row, the branch
 * line and the DevTools card, under the fold. History now has its own screen (§2.1) and the
 * marking surface shows only what you are marking.
 *
 * The live row is drawn only once it holds something: a row saying "0 marks" over an empty
 * list is the panel narrating itself.
 */
export function renderSessions(
  sessions: PanelSession[],
  currentId: string,
  opts: SessionListOptions,
): string {
  const current = sessions.find((s) => s.id === currentId)
  if (current === undefined || (current.marks === 0 && current.sent_at === '')) return ''
  return `<p class="secl">This session</p>${renderSession(current, opts)}`
}

/** Whether anything on this tab is still moving — what the panel's poll timer keys off. */
export function anyLive(sessions: PanelSession[]): boolean {
  return sessions.some((s) => s.sent_at !== '' && !isSettled(s))
}

/**
 * The whole list, for the screen the panel OPENS on (§2.1). Newest first, live one included.
 *
 * The empty state is not the change list's ("Nothing picked yet. Click anything on the
 * page.") — that copy is about a page, and this screen is about a history. A designer who
 * has sent nothing needs to be told what this list will contain, and pointed at the button
 * that starts one.
 */
export function renderAllSessions(sessions: PanelSession[], opts: SessionListOptions): string {
  if (sessions.length === 0) {
    // WHY IT MIGHT BE EMPTY when the designer knows they built something: this list lives
    // per TAB and for the life of the BROWSER (chrome.storage.session). A new tab, or a
    // Chrome that has been restarted, starts blank — and a blank list with no explanation
    // reads as a broken feature rather than an empty one.
    return (
      '<div class="empty"><p>No sessions on this tab yet.<br><br>' +
      'Mark up the page and press Build — every build shows up here with its status, ' +
      'a link to the run and a link to the pull request.<br><br>' +
      'This list belongs to <em>this tab</em> and lasts as long as the browser is open.' +
      '</p></div>'
    )
  }
  return newestFirst(sessions)
    .map((session) => renderSession(session, opts))
    .join('')
}
