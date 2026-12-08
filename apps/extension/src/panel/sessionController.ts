import { panelServer } from './panelServer'
import { anyLive, renderAllSessions, renderSessions } from './sessionList'
import { loadSessions, saveSessions } from '../tabSessionStore'
import {
  applyStatus,
  isSettled,
  linkFor,
  markSent,
  polling,
  rename,
  reviveSessions,
  syncCurrent,
} from './sessions'
import type { BuildStatusResult, ContentToWorker, DraftSession } from '../types/messages'
import type { FooterAction } from './panelView'
import type { LedgerNote } from './sessionMarks'
import type { PanelSession } from './sessions'

/**
 * The session list, as a thing with a lifetime: storage, the poll timer, and the one piece of
 * transient state the list has (which row is being renamed).
 *
 * SPLIT OUT OF panel.ts, which is the wiring file and was already the biggest thing in the
 * panel. Everything that DECIDES is in sessions.ts (pure) and everything that DRAWS is in
 * sessionList.ts (strings); this is the part that cannot be tested without chrome, and so it
 * is kept to bookkeeping — read, fold, write, repaint.
 *
 * PER TAB, RE-READ ON EVERY SYNC. A docked panel is not tied to one tab: the designer
 * switches tabs and the same panel is now looking at a different draft and a different
 * history. Keying the in-memory copy on the tab id it came from is what stops one tab's
 * sessions being written over another's.
 */

/** Live enough to be worth asking about; matched to the workflow builder's own 5s cadence. */
const POLL_MS = 5000

export interface SessionsController {
  /** Fold the current draft into the list and persist. */
  /** `tab` is the tab the draft was READ from — never re-resolved here, see DraftView.tab. */
  sync(
    draft: DraftSession | null | undefined,
    marks: number,
    route: string,
    tab: number | null
  ): Promise<void>
  /** The live session's row, drawn above its marks on the marking screen. */
  chunk(): string
  /** Every session on this tab, rendered for the list screen, and how many there are. */
  all(): { html: string; count: number }
  /** One session by id — what a row click needs to decide where to go. */
  byId(id: string): PanelSession | null
  /** The session the draft belongs to — or, while one is being viewed, that one. */
  current(): PanelSession | null
  /**
   * Show a past session on the marking screen, as it looked right after Build. The live
   * draft's own id — or '' — means the draft itself, and ends viewing.
   */
  view(id: string): void
  /** True while a past session is on the marking screen instead of the live draft. */
  viewing(): boolean
  /** Stamp the current session as sent, under the id the server acknowledged. */
  sent(buildId: string): Promise<void>
  /** Handle a click inside the list. True when it was a session control. */
  click(target: Element): boolean
  /** True while a name is being edited — the caller must not repaint over the input. */
  editing(): boolean
  /** Commit whatever is in the open rename input (Enter or blur). */
  commitRename(value: string): Promise<void>
  /** Bind the rename keys inside one container. Called once per screen that draws rows. */
  wireRename(container: HTMLElement): void
}

export function createSessions(repaint: () => void): SessionsController {
  let sessions: PanelSession[] = []
  let currentId = ''
  // THE SESSION BEING LOOKED AT instead of the live draft, '' when none. Set by the list
  // row (panel.ts → view), and it ENDS when the draft moves under it — a new mark, a
  // renewed draft (Mark up this page), the designer opening the live row — because a past
  // build must never sit over marks being made now. Transient like `renaming`, never
  // persisted.
  let viewedId = ''
  let loadedFor: number | null = null
  let renaming: string | null = null
  // WHETHER THE RENAME INPUT HAS ACTUALLY BEEN PAINTED — the second half of `editing()`.
  //
  // `repaint` here is panel.ts's guarded repaint (`if (!editing()) draw()`), and for one
  // whole release `editing()` was just `renaming !== null` — so the click that OPENS a
  // rename set `renaming` and then called a repaint its own state had already vetoed. The
  // input was never rendered, and the focus()/select() below it no-opped into nothing:
  // pressing a name on the listing page did nothing visible, on every row. The guard
  // exists to protect a half-typed name in an input ON SCREEN; before the
  // draw there is no input and nothing to protect, so `editing()` is true only once the
  // renderers have actually emitted the input.
  let renamePainted = false
  // Which rows' per-mark accordions are open. Transient like `renaming`, and held HERE for
  // the same reason: the rows are replaced wholesale on every repaint, so open state kept
  // only in the DOM would slam shut on every 5s poll tick.
  const openLedgers = new Set<string>()
  // What the ON-DEMAND ledger fetch is doing per row (see toggleLedger): 'loading' while
  // the one in-flight ask is out, 'failed' when it came back with nothing (cleared on
  // close, so reopening is the retry), 'absent' when the server answered fine but carries
  // no ledger at all — an older backend, which asking again cannot change.
  const ledgerNotes = new Map<string, LedgerNote>()
  let timer: ReturnType<typeof setInterval> | null = null

  async function persist(): Promise<void> {
    if (loadedFor === null) return
    await saveSessions(loadedFor, sessions)
  }

  /** Whose row the marking screen is about: the viewed session while there is one. */
  const shownId = (): string => (viewedId !== '' ? viewedId : currentId)

  /** The live draft is not what it was when viewing began: a new id, or marks that moved. */
  function draftMoved(draft: DraftSession, marks: number): boolean {
    if (draft.build_id !== currentId) return true
    const live = sessions.find((s) => s.id === currentId)
    return live !== undefined && live.marks !== marks
  }

  /** The one build-status question this module ever asks — the poll and the on-demand
   *  ledger fetch are the SAME request, so an older worker answers both identically. */
  function ask(id: string): Promise<BuildStatusResult> {
    return chrome.runtime.sendMessage<ContentToWorker, BuildStatusResult>({
      kind: 'build-status',
      build_id: id,
    })
  }

  /**
   * Ask the worker where each unsettled build got to.
   *
   * SEQUENTIAL AND SMALL. A tab's list is a handful of rows and this runs on a timer; firing
   * them in parallel would buy nothing and make the log harder to read when one 404s.
   */
  async function pollOnce(): Promise<void> {
    const live = polling(sessions)
    if (live.length === 0) {
      // AND STOP, rather than ticking on doing nothing. This returned bare, so the only
      // `stop()` — at the bottom of this function — was unreachable whenever the list
      // arrived with nothing live in it. A tab switch does exactly that, and the old
      // start-only helper could not stop anything — so the PREVIOUS tab's timer survived and
      // woke the panel every 5s for the life of the document.
      stop()
      return
    }
    let moved = false
    for (const session of live) {
      const answer = await ask(session.id)
      const before = sessions
      sessions = applyStatus(sessions, answer)
      if (sessions !== before) moved = true
    }
    if (moved) {
      await persist()
      // NOT WHILE A NAME IS BEING TYPED. The list is replaced wholesale on every repaint, so
      // a poll landing mid-rename would take the input — and the half-typed name in it — off
      // the screen. The row's status is five seconds stale; the designer's typing is not
      // recoverable.
      if (renaming === null) repaint()
    }
    // STOPS THE MOMENT THEY ALL SETTLE (§2.5). The other half — the panel closing — needs no
    // code: the document is torn down and the interval goes with it.
    if (!anyLive(sessions)) stop()
  }

  /**
   * Match the timer to the list — START it, STOP it, or leave it alone.
   *
   * It was `start()`, which could only ever do the first of those. Every caller reaches it
   * after the list has CHANGED (a sync, a new send), so "there is nothing live any more" is
   * exactly as reachable there as "there is something live now", and only one of the two
   * was handled.
   */
  function retune(): void {
    if (!anyLive(sessions)) return stop()
    if (timer !== null) return
    timer = setInterval(() => void pollOnce(), POLL_MS)
    // The first answer should not wait a whole tick: a build that fails in nine seconds (a
    // missing repo) would otherwise read as "sent" for five of them.
    void pollOnce()
  }

  function stop(): void {
    if (timer === null) return
    clearInterval(timer)
    timer = null
  }

  /**
   * Open or close one row's per-mark accordion from its disclosure line. For one round the
   * whole sent row was the toggle too; since round three a press on the row OPENS the session
   * instead (panel.ts → `view`), and the disclosure line is again the only in-place toggle.
   *
   * Opening a row that holds no ledger yet is what triggers the on-demand fetch below;
   * closing a row whose fetch FAILED forgets the failure, so the next open is the retry.
   */
  function toggleLedger(id: string): void {
    if (openLedgers.delete(id)) {
      if (ledgerNotes.get(id) === 'failed') ledgerNotes.delete(id)
    } else {
      openLedgers.add(id)
      fetchLedger(id)
    }
    repaint()
  }

  /**
   * ONE build-status ask for a row whose ledger the poll never delivered — a build sent
   * before the panel was open, polled off a backend that had not written outcomes yet, or
   * settled so fast the poll stopped first. Reuses the poll's own request and fold
   * (`applyStatus`), so the row learns everything the answer carries, not just the marks.
   * `ledgerNotes` is both the in-flight latch (never two asks for one row) and the words
   * the accordion shows meanwhile — loading, could-not-load, or the honest 'absent' for a
   * backend that predates per-mark outcomes and cannot be asked into having them.
   */
  function fetchLedger(id: string): void {
    const session = sessions.find((s) => s.id === id)
    if (session === undefined || session.sent_at === '' || session.ledger !== undefined) return
    if (ledgerNotes.has(id)) return
    ledgerNotes.set(id, 'loading')
    void (async () => {
      const answer = await ask(id)
      if (!answer.ok) {
        ledgerNotes.set(id, 'failed')
      } else {
        if (answer.marks === undefined) ledgerNotes.set(id, 'absent')
        else ledgerNotes.delete(id)
        const before = sessions
        sessions = applyStatus(sessions, answer)
        if (sessions !== before) await persist()
        // The answer may also reveal the build is still MOVING — hand it to the poll.
        retune()
      }
      repaint()
    })()
  }

  return {
    async sync(draft, marks, route, tab) {
      // THE TAB THE DRAFT CAME FROM, not whichever one is active by the time this runs. It
      // used to re-resolve the active tab, so a switch during `refreshList` folded this
      // tab's live session into the other tab's stored list — two tabs' work in one history,
      // persisted, which is the cross-contamination the per-tab store exists to prevent.
      const id = tab
      if (id === null) return
      if (loadedFor !== id) {
        sessions = reviveSessions(await loadSessions(id))
        loadedFor = id
        renaming = null
        renamePainted = false
        // Another tab's rows are another list — an id here would open a stranger's row.
        openLedgers.clear()
        ledgerNotes.clear()
        viewedId = ''
      }
      if (draft === null || draft === undefined) {
        // No draft on this tab (a chrome:// page, a tab that predates the extension). The
        // history stays on screen; there is simply no current row.
        currentId = ''
        return
      }
      // A focus refresh carries the same draft and ends nothing; a mark or a renewal does.
      if (viewedId !== '' && draftMoved(draft, marks)) viewedId = ''
      currentId = draft.build_id
      sessions = syncCurrent(sessions, draft, marks, route)
      await persist()
      retune()
    },
    chunk() {
      const html = renderSessions(sessions, shownId(), {
        renaming,
        appBase: panelServer().appBase,
        openLedgers,
        ledgerNotes,
      })
      if (renaming !== null && html.includes('data-rename-input')) renamePainted = true
      return html
    },
    all() {
      const html = renderAllSessions(sessions, {
        renaming,
        appBase: panelServer().appBase,
        openLedgers,
        ledgerNotes,
      })
      if (renaming !== null && html.includes('data-rename-input')) renamePainted = true
      return { html, count: sessions.length }
    },
    byId(id) {
      return sessions.find((s) => s.id === id) ?? null
    },
    current() {
      return sessions.find((s) => s.id === shownId()) ?? null
    },
    view(id) {
      if (id === currentId || id === '') {
        viewedId = ''
        return
      }
      viewedId = id
      // OPEN, so the marks are the first thing seen — the point of going inside. A row
      // whose poll never carried a ledger fetches it now, as the disclosure line would.
      openLedgers.add(id)
      fetchLedger(id)
    },
    viewing() {
      return viewedId !== ''
    },
    async sent(buildId) {
      if (currentId === '') return
      sessions = markSent(sessions, currentId, buildId, new Date().toISOString())
      // The server's id wins, so the row and the poll agree about what to ask for.
      if (buildId !== '') currentId = buildId
      await persist()
      retune()
    },
    click(target) {
      // A CLICK INSIDE THE OPEN RENAME INPUT IS NOT A CLICK ON THE ROW. Placing a caret is
      // the most ordinary thing to do in a text field, and it fell through to the row
      // handler — which navigates to the marking screen, discarding the half-typed name and
      // taking the focus with it. Claimed here because this module owns the rename state.
      if (target.closest('input[data-rename-input]') !== null) return true
      const open = target.closest('button[data-open]')
      if (open !== null) {
        void chrome.tabs.create({ url: open.getAttribute('data-open') ?? '' })
        return true
      }
      // The failed on-demand fetch's own line: pressing it retries in place (R6 — a
      // failure must leave something to press). Before data-ledger, so the retry never
      // reads as a toggle and closes the accordion it is trying to fill.
      const retry = target.closest('button[data-ledger-retry]')
      if (retry !== null) {
        const id = retry.closest('.item.ses')?.getAttribute('data-session') ?? ''
        if (id !== '') {
          ledgerNotes.delete(id)
          fetchLedger(id)
          repaint()
        }
        return true
      }
      // The per-mark accordion's disclosure line — the in-place toggle. Claimed here, before
      // the row handlers in panel.ts, because the row it sits in is also a control (the list
      // screen opens the session), and because this module owns the open set the repaint
      // redraws from.
      const ledger = target.closest('button[data-ledger]')
      if (ledger !== null) {
        const id = ledger.closest('.item.ses')?.getAttribute('data-session') ?? ''
        if (id !== '') toggleLedger(id)
        return true
      }
      const name = target.closest('button[data-rename]')
      if (name !== null) {
        // WHICH OF THE TWO COPIES WAS CLICKED, captured before the repaint destroys the row.
        //
        // The live session is rendered TWICE with the same `renaming` id — `renderSessions`
        // into `#listwrap` on the marking screen and `renderAllSessions` into `#sessions` on
        // the list screen — so `document.querySelector` returned the first in TREE ORDER, and
        // `#listScreen` is written before `#workScreen` in SHELL_HTML. Clicking a name on the
        // marking screen therefore focused the list screen's copy, which is inside `[hidden]`
        // and so `display: none`: `.focus()` and `.select()` are silent no-ops on it, and the
        // field the designer just clicked got neither. `panel.ts` already wires rename
        // listeners on both containers "because the name is in two places"; this lookup was
        // never given the same treatment.
        //
        // The CONTAINER survives the repaint (only its contents are replaced), which is what
        // makes holding the reference across it safe — the clicked button itself does not.
        const screen = name.closest('.listwrap')
        renaming = name.getAttribute('data-rename')
        // Not painted yet — which is exactly what lets the guarded repaint below actually
        // draw the input. See renamePainted above for the bug this fixed.
        renamePainted = false
        repaint()
        // Focus after the repaint has put the input on screen. The list is replaced
        // wholesale, so the element the designer clicked no longer exists by now.
        const input = (screen ?? document).querySelector<HTMLInputElement>(
          'input[data-rename-input]'
        )
        input?.focus()
        input?.select()
        return true
      }
      // THE ROW ITSELF IS NOT CLAIMED. Round two made the whole sent row the ledger toggle (a
      // 12px line was the only hitbox); round three replaced that with opening the session,
      // which is navigation and so belongs to panel.ts. Falling through is what lets the list
      // screen do it — draft row and sent row alike.
      return false
    },
    editing() {
      // Both halves, on purpose: `renaming` set is the intent, `renamePainted` is the
      // input actually being on screen — the only thing a repaint could destroy.
      return renaming !== null && renamePainted
    },
    /**
     * Committing a rename.
     *
     * DELEGATED, like everything else in this list: the input is created by a repaint and
     * destroyed by the next one, so a listener bound to the element itself would have to be
     * rebound on every draw — the bookkeeping that ends with a control that silently stops
     * working. Enter and blur both commit (a designer who clicks away has finished typing);
     * Escape abandons, and is the only way to keep the old name.
     */
    wireRename(container) {
      const input = (event: Event) =>
        (event.target as Element).closest('input[data-rename-input]') as HTMLInputElement | null
      container.addEventListener('keydown', (event) => {
        const field = input(event)
        if (field === null) return
        const key = (event as KeyboardEvent).key
        if (key !== 'Enter' && key !== 'Escape') return
        event.preventDefault()
        // Escape commits the name the row ALREADY has: the edit closes and nothing changes.
        void this.commitRename(key === 'Enter' ? field.value : '')
      })
      container.addEventListener(
        'focusout',
        (event) => {
          const field = input(event)
          if (field !== null) void this.commitRename(field.value)
        },
        true,
      )
    },
    async commitRename(value) {
      const id = renaming
      renaming = null
      renamePainted = false
      if (id === null) return
      sessions = rename(sessions, id, value)
      await persist()
      repaint()
    },
  }
}

/**
 * Which of the footer's three controls is on screen.
 *
 * ORDER MATTERS AND IT IS NOT ARBITRARY: the pull request beats the run, because it is the
 * thing the designer pressed Build to get; the run beats the clear, because a sent session
 * has nothing left to clear.
 *
 * HERE RATHER THAN IN panel.ts because both of its answers are already computed here —
 * `linkFor` and the app base — and panel.ts is the wiring file, which is up against the
 * 500-line ceiling with no split of its own to fall back on.
 */
export function footerFor(
  current: PanelSession | null,
  sent: boolean,
  marks: number,
): FooterAction {
  if (sent && current !== null && current.pr_url) return { kind: 'see-pr', url: current.pr_url }
  // A LOCAL-plane build gets the same go-button: `linkFor` keys it by the cloud twin and
  // the web hand-off fires `varic://` at the desktop app. (It was a static caption while
  // the web app was the wrong door.)
  if (sent && current !== null) return { kind: 'see-build', url: linkFor(panelServer().appBase, current) }
  return { kind: 'clear', enabled: marks > 0 }
}

/** Re-exported so panel.ts reads the state it renders from one place. */
export { isSettled, linkFor }
