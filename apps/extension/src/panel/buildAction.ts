import { ensureContentScript } from './ensureContentScript'
import type { SubmitResult, ToContent } from '../types/messages'

/**
 * "Press Build" as a pure-ish function: it talks to chrome and returns the ONE LINE the
 * panel should show. Split out of panel.ts so it can be tested — panel.ts touches `document`
 * at module scope, so importing it in a test loads a DOM it does not have.
 *
 * R6: every failure ends in something to press. The failure this exists for is the most
 * common first-run experience there is — `chrome.tabs.sendMessage` REJECTS when the tab has
 * no content script listening, which is true of every tab that was already open when the
 * extension was installed or reloaded, and permanently true of chrome:// pages, the Web
 * Store and the PDF viewer. Unhandled, that rejection left the panel stuck on "Building…"
 * with the button disabled and no way out but closing the popup.
 */

/** Not signed-in, not an error — the panel disables Build for that. */
export const NO_TAB = 'No active tab.'

// Reached only when on-demand injection ALSO failed, which means Chrome will not let any
// extension touch this tab. So it no longer says "reload the page" — that advice was for a
// cause `ensureContentScript` now fixes itself, and following it cannot help. It also no
// longer names Build, because all four panel actions share this one line.
export const NO_RECEIVER =
  'Varic cannot run on this tab. Chrome blocks extensions on its own pages, the Web Store ' +
  'and PDFs — open the site you want to mark up.'

/**
 * What the panel gets back: the line to show, the build id when it was accepted, and the
 * refusal code when it was not.
 *
 * FIELDS RATHER THAN ONE STRING, because the panel has to DO something with the outcome as
 * well as say it: the session row is stamped with the id the server acknowledged, and a 404
 * turns the destination card red. The only other way to get either would be to parse it back
 * out of a sentence written for a human. A display string is not a protocol.
 */
export interface BuildOutcome {
  line: string
  /** '' unless the build was accepted. */
  buildId: string
  /**
   * The refusal's code, '' when there was nothing to refuse. `http_404` is the site lookup's
   * answer arriving by a different road: the origin belongs to no project this account can
   * build to, and the panel turns that into the connect card rather than into a sentence.
   */
  error: string
}

export async function buildOnActiveTab(): Promise<BuildOutcome> {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true })
  if (tab?.id === undefined) return { line: NO_TAB, buildId: '', error: '' }
  const missing = await ensureContentScript(tab.id)
  if (missing !== '') return { line: missing, buildId: '', error: '' }
  let result: SubmitResult
  try {
    result = await chrome.tabs.sendMessage<ToContent, SubmitResult>(tab.id, { kind: 'build-now' })
  } catch {
    // "Could not establish connection. Receiving end does not exist." — the tab has no
    // content script. Deliberately not distinguished from any other transport rejection:
    // the action the designer takes is the same either way.
    return { line: NO_RECEIVER, buildId: '', error: '' }
  }
  return result.ok
    ? { line: accepted(result), buildId: result.build_id, error: '' }
    : { line: refused(result), buildId: '', error: result.error }
}

/**
 * What the designer reads when a build is refused.
 *
 * THE SERVER'S OWN SENTENCE, whenever there is one. Every 4xx on these routes carries a
 * `detail` written for a human — "This capture covers 11 pages; the limit is 10 — split the
 * marks and press Build more than once" — and this line used to print `Failed: http_400`
 * instead, discarding all of it. A code is for a log; a designer needs the sentence.
 *
 * The code is still appended when it adds anything, because "which 4xx" is the first thing
 * anyone reading a screenshot of this asks.
 */
function refused(result: Extract<SubmitResult, { ok: false }>): string {
  // `?? ''`, not `=== ''`: the panel and the worker are separately loaded bundles, so a
  // reply may come from a worker built before `detail` existed. Rendering the string
  // "undefined" at a designer is the exact class of failure this function was fixing.
  const detail = result.detail ?? ''
  if (detail === '') return `Failed: ${result.error}`
  const code = result.error.startsWith('http_') ? ` (${result.error})` : ''
  return `${detail}${code}`
}

/**
 * What the designer reads when it worked — including what the server disagreed with.
 *
 * Warnings arrive on a 202 and used to be dropped on arrival: typed as `string[]`, rendered
 * nowhere. An unknown capture mode is exactly the kind of thing that then goes unnoticed for
 * weeks. The count is always shown; the first detail is shown because one specific sentence
 * beats a number.
 */
function accepted(result: Extract<SubmitResult, { ok: true }>): string {
  const notes = result.warnings ?? []
  if (notes.length === 0) return `Accepted — ${result.build_id}`
  const first = notes[0].detail || notes[0].code
  const more = notes.length > 1 ? ` (+${notes.length - 1} more)` : ''
  return `Accepted — ${result.build_id} · ${first}${more}`
}
