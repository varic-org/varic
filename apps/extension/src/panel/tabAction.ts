import { NO_RECEIVER, NO_TAB } from './buildAction'
import { ensureContentScript } from './ensureContentScript'
import type { ChangeRow } from '../packet/draftSummary'
import type { DevtoolsResult, DraftListResult, DraftSession, ToContent } from '../types/messages'
import type { Mode } from '../overlay/modeDock'

/**
 * Everything the panel can ask the page to do, other than Build.
 *
 * THIS FILE EXISTS BECAUSE FOUR OF THE FIVE MESSAGES WERE UNREACHABLE. The content script
 * has listened for `overlay-toggle` and the three `devtools-*` messages since the waves that
 * built them, and nothing ever sent one — every capture mode was wired into the controller
 * and none of them had a button. The ladder was complete and could not be started.
 *
 * Same shape and same failure handling as buildAction.ts: `chrome.tabs.sendMessage` REJECTS
 * on a tab with no content script (any tab open before the extension loaded, and every
 * chrome:// page), so each call ends in a line the panel can show rather than a rejected
 * promise nobody catches.
 */

export async function activeTabId(): Promise<number | null> {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true })
  return tab?.id ?? null
}

/** Arm or disarm the in-page overlay. Returns the line to show, or '' when it worked. */
export async function setOverlay(on: boolean): Promise<string> {
  const id = await activeTabId()
  if (id === null) return NO_TAB
  const missing = await ensureContentScript(id)
  if (missing !== '') return missing
  try {
    await chrome.tabs.sendMessage<ToContent, unknown>(id, { kind: 'overlay-toggle', on })
  } catch {
    return NO_RECEIVER
  }
  return ''
}

/**
 * Start / Capture / Discard a DevTools recording, or ask what state one is in.
 *
 * IT RETURNS THE REPLY, NOT A LINE. It used to flatten all five variants into one string here,
 * which was fine while a card with its own heading and body carried most of the meaning. The
 * status line is now the only place a verdict lands, and it needs the parts: which of the four
 * verdicts this is (two of them are failures and must tint), the verdict's `body` and `action`
 * (computed since the capture ladder was built and dropped on this floor ever since), and the
 * `cost` note that explains an otherwise inexplicable 780ms freeze. `devtoolsMode.ts` owns the
 * copy now — one module deciding what the designer reads, instead of a transport doing it.
 *
 * A TRANSPORT FAILURE COMES BACK AS THE `error` VARIANT rather than as a rejection, same as
 * every other function in this file: the panel must always have something to print. Shape it
 * with `failureLine`.
 */
export async function devtools(
  kind: 'devtools-start' | 'devtools-capture' | 'devtools-discard' | 'devtools-state',
): Promise<DevtoolsResult> {
  const id = await activeTabId()
  if (id === null) return { kind: 'error', error: NO_TAB }
  const missing = await ensureContentScript(id)
  if (missing !== '') return { kind: 'error', error: missing }
  try {
    const result = await chrome.tabs.sendMessage<ToContent, DevtoolsResult>(id, { kind })
    // UNDEFINED IS A REAL ANSWER. A tab still running a content script built before this
    // message existed has no listener for it, and Chrome resolves `sendMessage` with
    // `undefined` rather than rejecting. Treating that as an error is what keeps the panel
    // from lighting a button over a recording it cannot actually reach.
    return result ?? { kind: 'error', error: 'This page did not answer.' }
  } catch {
    return { kind: 'error', error: NO_RECEIVER }
  }
}

/**
 * The failure, as a line. `NO_TAB` and `NO_RECEIVER` are already whole sentences written for a
 * designer; anything else came off an exception and needs saying so.
 */
export function failureLine(error: string): string {
  return error === NO_TAB || error === NO_RECEIVER ? error : `Failed: ${error}`
}

/** The page answered an arm with a refusal: panel and page are different builds. */
export const NOT_ARMED = 'This page could not arm that tool. Reload the page and try again.'

/**
 * Arm one capture mode on the page, or disarm with `null`.
 *
 * The panel's mode row replaces the popup's single "Mark up this page" toggle: a docked
 * panel shows which mode is armed the whole time it is armed, so the mode IS the arming.
 */
export async function setMode(mode: Mode | null): Promise<string> {
  const id = await activeTabId()
  if (id === null) return NO_TAB
  const missing = await ensureContentScript(id)
  if (missing !== '') return missing
  try {
    const reply = await chrome.tabs.sendMessage<ToContent, unknown>(id, { kind: 'overlay-mode', mode })
    // The page REFUSED: it is a build that cannot arm this mode. Said as a problem, so the
    // caller lights no button over a page where nothing was armed.
    if ((reply as { ok?: unknown } | undefined)?.ok === false) return NOT_ARMED
  } catch {
    return NO_RECEIVER
  }
  return ''
}

/**
 * Which branch the NEXT BUILD opens against. '' hands the question back to the project default.
 *
 * SENT TO THE PAGE, like every other panel action, because the page is what builds the packet
 * — see `ToContent.branch-choose` for why no other home for this value is safe. Same shape and
 * same failure handling as `setMode`: a tab that cannot receive it ends in a line the panel
 * can print, never a rejected promise.
 */
export async function chooseBranch(branch: string): Promise<string> {
  const id = await activeTabId()
  if (id === null) return NO_TAB
  const missing = await ensureContentScript(id)
  if (missing !== '') return missing
  try {
    await chrome.tabs.sendMessage<ToContent, unknown>(id, { kind: 'branch-choose', branch })
  } catch {
    return NO_RECEIVER
  }
  return ''
}

/**
 * The change list, as the page currently has it.
 *
 * `problem` rather than a throw or a null: the list is on screen at all times, and every way
 * of failing to read it (no tab, a chrome:// page, a tab that predates the extension) has to
 * end in a line the panel can print under an empty list. R6.
 */
export interface DraftView {
  rows: ChangeRow[]
  route: string
  problem: string
  /**
   * WHICH TAB THIS VIEW WAS READ FROM. `null` when there was none to read.
   *
   * The panel is one document watching whichever tab is active, and everything after this
   * read is async — so a designer switching tabs mid-refresh made `sessionController.sync`
   * resolve a DIFFERENT tab id than the draft came from, and fold one tab's live session
   * into the other tab's stored list. Carrying the id with the answer is what makes the two
   * halves of one refresh describe one tab.
   */
  tab: number | null
  /**
   * The page's `location.origin` — the ONLY spelling the backend's site lookup can match.
   *
   * NOT `route`, which is host+path and has no scheme: `ProjectSiteOrigin.normalize` bails on
   * a string with no scheme and hands it straight back, so it matches no claimed origin and
   * every properly-connected site would report as unconnected forever, silently. '' on a tab
   * with no content script, which is what the panel reads as "Varic can't run here".
   */
  origin: string
  /** The origin the MARKS were made on. Differs from `origin` only after a navigation the
   *  draft outlived — the one case where Build must be refused. '' with no draft. */
  marksOrigin: string
  /**
   * The branch the next build opens against, '' for the project default.
   *
   * READ FROM THE PAGE ON EVERY REPAINT rather than remembered here, so the branch the card
   * names is the branch `site()` will stamp on the packet. '' on a tab with no content script,
   * which is the same thing the picker's own card cannot be reached from.
   */
  branch: string
  /**
   * The draft's own identity — what the session row is named after and keyed on. `null` when
   * the tab has no draft, or when the page is running a content script built before sessions
   * existed: the panel then draws marks with no session row rather than inventing one.
   */
  session?: DraftSession | null
}

const EMPTY_VIEW = {
  rows: [],
  route: '',
  session: null,
  origin: '',
  marksOrigin: '',
  branch: '',
  tab: null,
}

async function draftMessage(message: ToContent): Promise<DraftView> {
  const id = await activeTabId()
  if (id === null) return { ...EMPTY_VIEW, problem: NO_TAB }
  const missing = await ensureContentScript(id)
  if (missing !== '') return { ...EMPTY_VIEW, problem: missing }
  try {
    const result = await chrome.tabs.sendMessage<ToContent, DraftListResult>(id, message)
    return {
      tab: id,
      rows: result.rows,
      route: result.route,
      session: result.session ?? null,
      // OPTIONAL ON THE WIRE. The panel and the content script are separately loaded
      // bundles, so a designer can be on a page injected before this field existed — and a
      // page that cannot say where it is reads as a tab we cannot check, never as one whose
      // origin is the empty string matched against the server.
      origin: result.origin ?? '',
      marksOrigin: result.marks_origin ?? '',
      branch: result.branch ?? '',
      problem: '',
    }
  } catch {
    return { ...EMPTY_VIEW, problem: NO_RECEIVER }
  }
}

export const listDraft = (): Promise<DraftView> => draftMessage({ kind: 'draft-list' })
export const clearDraft = (): Promise<DraftView> => draftMessage({ kind: 'draft-clear' })
export const dropEntry = (entryId: string): Promise<DraftView> =>
  draftMessage({ kind: 'entry-remove', entry_id: entryId })
/**
 * "Mark up this page" over a SENT session. The page opens a fresh draft through the same
 * path the next mark takes (§7) and answers with the new — empty — list; over an UNSENT
 * draft it changes nothing and answers with the list as it stands. The distinction lives in
 * the page, which owns the draft; the panel only ever asks.
 */
export const renewDraft = (): Promise<DraftView> => draftMessage({ kind: 'draft-renew' })
