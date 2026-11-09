import { devPressed } from './panelShell'
import { devtools, failureLine } from './tabAction'
import type { DevtoolsResult } from '../types/messages'
import type { PanelView } from './panelView'

/**
 * DevTools capture, as the fifth button in the mode row.
 *
 * IT WAS A CARD, AND THE CARD WAS TAKING A BASELINE NOBODY ASKED FOR. `panel.ts` called
 * `startOnce()` on every panel open, which froze the customer's page for 107.6ms (782.6ms at
 * 6x CPU — the measured table is in `devtools/baseline.ts`) for a feature most sessions never
 * touch. The reasoning was good: a designer who tweaks for a minute and only then presses a
 * button has lost the "from" half of every `21px -> 28px`. The price was not. The button press
 * is the only trigger now — that history must stay true — and the sentence a designer reads
 * before they go into DevTools says plainly that this is where the baseline is taken.
 *
 * ONE BUTTON, ONE NAME, TWO MEANINGS. The control is a toggle with the pickers' press grammar:
 * unlit `DevTools` takes the baseline and starts recording; clicking it lit deactivates. The
 * face never changes — deactivating auto-captures, so no press is left for a `Stop` face to
 * name. The middle press — `Capture` — is gone: once the baseline is held, the PAGE captures
 * automatically about a second after each DevTools edit settles (`devtools/autoCapture.ts`),
 * each capture replacing the last per §6.4.
 *
 * DEACTIVATING FLUSHES FIRST. An edit made moments before the press is still inside the auto
 * capture's debounce window, and ending the recording would drop it — destroying work the
 * designer watched themselves do (the R5 sin). So the press runs one final capture, at the
 * same price the old manual Capture press cost, and only then the discard — the same
 * `devtools-discard` the Build path (`sent()`) has always used.
 *
 * THE STATE LIVES IN THE PAGE, NOT HERE. What is held below is only this panel's last view of
 * it, corrected on every repaint by `sync()`. A panel outlives any one document — switching
 * tabs re-points it at a page it has never spoken to — and a lit control over a page with no
 * recording is the one lie this control cannot afford.
 */
export interface DevtoolsMode {
  /** The one press: baseline + start recording if none is held, stop if one is. */
  press(): Promise<void>
  /**
   * ONE ACTIVE THING AT A TIME. A picker press while a recording is on ends the recording
   * FIRST — the same stop path clicking the lit control takes, final flush included, so an
   * edit still inside the auto capture's debounce window is not dropped. Resolves `true` when
   * no recording is left (it stopped, or none was running) and the arm may proceed; `false`
   * when the page never confirmed the stop — the caller must NOT arm over a live recording,
   * and the failure line is already on the status line.
   */
  stopForArm(): Promise<boolean>
  /** Re-read the page's own answer. Draws; never writes the status line. */
  sync(): Promise<void>
  /** This panel's last view of whether the page is recording. For the picker-press stop. */
  recording(): boolean
  /**
   * A SENT BUILD ENDS THE RECORDING (L6). The page still carries the designer's tweaks and so
   * does the pull request, so a capture after this would re-report `16 -> 24` on top of a PR
   * that already has it. Returns the clause to append to the build's own success line — the
   * state change is not left silent, because the next press would otherwise mean something
   * different from what the designer last learned it meant.
   */
  sent(): Promise<string>
}

const ARMING = 'Taking a baseline — this page will not respond while we read its CSS.'
const STOPPING = 'Stopping — taking one last look at what changed…'
const GO_EDIT =
  "Edit values in DevTools' Styles pane — changes are captured automatically. Click DevTools again, or pick any other tool, when you're done."
const STOPPED = 'Recording stopped — your captured changes stay in the list.'
/**
 * The honest zero. "Your captured changes stay in the list" over a session that captured
 * nothing promises rows that are not there — the designer goes looking for them. Which line
 * prints is decided by the captures mirror read at stop time, before anything zeroes it —
 * and only when the final flush could actually see: a blind sweep's zero proves nothing,
 * so it prints its own verdict instead (stop() below).
 */
const STOPPED_EMPTY = 'Recording stopped — nothing changed, so nothing was captured.'
/**
 * ` · ` and not a bare space: `buildAction.accepted()` already joins its own extra notes onto
 * the build line with that separator, so this reads as one more note rather than as a second
 * sentence run into the build id — "Accepted — bld_x The DevTools recording ended" has no
 * punctuation between the two facts at all.
 */
const ENDED =
  ' · The DevTools recording ended with this build — press DevTools to take a new baseline.'

/**
 * The page did not confirm the discard, so the recording is whatever it was. Said out loud
 * rather than left silent: the button beside this line is about to re-sync and relight
 * pressed, and a designer who is not told will read that as the recording surviving on
 * purpose.
 */
const NOT_ENDED =
  ' · The DevTools recording could not be ended — check the page before building again.'

const STOP_FAILED = 'The recording could not be stopped — check the page, then click DevTools to try again.'

export function createDevtoolsMode(
  view: PanelView,
  refreshList: () => Promise<void>,
): DevtoolsMode {
  let recording = false
  let captures = 0
  let busy = false

  // `pressed` IS `recording` now (panelShell.devPressed): while a recording is on, nothing
  // else in the row can be armed — exclusivity is enforced, not painted around.
  const paint = (): void => view.devMode({ recording, captures, busy, pressed: devPressed(recording) })

  /**
   * The panel's view of the page's state, from whatever the page last said.
   *
   * ANYTHING THAT IS NOT A POSITIVE ANSWER IS IDLE — a discard, a failure, a tab that cannot
   * answer, a content script too old to know the question. A dark button under a live baseline
   * costs one redundant press that `devtoolsBridge.start` now answers from the baseline it is
   * already holding; a lit button under no baseline costs a silent re-baseline of a page the
   * designer has already tweaked.
   */
  function take(reply: DevtoolsResult): void {
    if (reply.kind === 'started') {
      recording = true
      captures = 0
      return
    }
    if (reply.kind === 'captured') {
      recording = true
      // ONLY A CAPTURE THAT LANDED COUNTS. The stop flush answers `captured` even when its
      // sweep found nothing (`nothing_changed` is a verdict, not a different kind), and the
      // stopped line below reads this mirror to decide between "your captured changes stay"
      // and "nothing was captured" — a no-op sweep counted as a capture would make the empty
      // stop claim rows that are not in the list.
      if (reply.changes > 0) captures += 1
      return
    }
    if (reply.kind === 'state') {
      recording = reply.recording
      captures = reply.captures
      return
    }
    recording = false
    captures = 0
  }

  /**
   * The status line after a START. Capture verdicts no longer land here: they arrive from the
   * page's own auto captures, whose channel is the page toast (`content/devtoolsControl.ts`) —
   * the panel learns the count on the next `sync()` and the marks through the draft broadcast.
   */
  function say(reply: DevtoolsResult): void {
    if (reply.kind === 'error') return view.status(failureLine(reply.error), 'bad')
    if (reply.kind !== 'started') return
    // THE COST NOTE IS PART OF THE ANSWER. `costNote` is null under 250ms and a sentence
    // above it; an unexplained 780ms freeze reads as a broken page, and the bridge has
    // returned this string since the day the baseline was measured with nothing printing it.
    const cost = reply.cost === null ? '' : ` ${reply.cost}`
    view.status(`${reply.message} ${GO_EDIT}${cost}`)
  }

  /**
   * The stop press: flush, then discard, then say so.
   *
   * THE FLUSH RESULT DECIDES NOTHING ABOUT THE DISCARD. A flush that found nothing changed is
   * still a stop; a flush that errored (the page went away mid-press) falls through to the
   * discard, which reports its own failure honestly. `take()` folds the flush in so the count
   * the designer last saw includes it.
   */
  async function stop(): Promise<void> {
    // THE PRE-FLUSH COUNT SURVIVES A FLUSH THAT NEVER ANSWERED. take() zeroes the mirror on
    // an `error` reply — right for the recording state, wrong as the answer to "did this
    // session capture anything?": a flush that could not run says nothing about the rows the
    // recording already landed (draft entries outlive the discard, and the page's discard()
    // answers `discarded` even with no session left). Only a flush that answered `captured`
    // gets a vote; otherwise the last synced count stands. Read before `refreshList`, which
    // is panel.ts's and runs `sync()` against a page that has just discarded — the mirror is
    // 0 by the time the stopped line prints, whatever this session actually captured.
    const before = captures
    const flush = await devtools('devtools-capture')
    take(flush)
    const kept = flush.kind === 'captured' ? captures : before
    const reply = await devtools('devtools-discard')
    await refreshList()
    if (reply.kind !== 'discarded') {
      // Same honesty rule as sent(): the page did not confirm, so the recording is whatever
      // it was — the re-sync corrects the button; this line must not claim an end.
      view.status(STOP_FAILED, 'bad')
      return
    }
    recording = false
    captures = 0
    if (kept > 0) {
      view.status(STOPPED)
      return
    }
    // A ZERO THE FLUSH COULD NOT VOUCH FOR IS NOT "NOTHING CHANGED". `blind` and
    // `invisible_route` mean the sweep could not see (captureVerdict.ts) — printing "nothing
    // changed" over one is the overclaim sent() refuses. The verdict's own headline carries
    // the honest answer, in the tone the toast already gives both failure verdicts.
    if (flush.kind === 'captured' && flush.verdict !== 'nothing_changed') {
      view.status(`Recording stopped — ${flush.headline}`, 'bad')
      return
    }
    view.status(STOPPED_EMPTY)
  }

  /** The start press's job: baseline, list, verdict — in that order. */
  async function start(): Promise<void> {
    const reply = await devtools('devtools-start')
    take(reply)
    // THE LIST FIRST, THE VERDICT LAST, and that order is a bug fix. `refreshList`
    // writes the mark count on this same line whenever it moves, so a line written
    // before it was overwritten by the count every single time.
    await refreshList()
    say(reply)
  }

  /**
   * One busy gate for every sweep. PAINTED BEFORE THE MESSAGE GOES, synchronously. The panel
   * is a separate document from the page it is about to freeze, so its spinner genuinely
   * animates through the freeze — but only if the frame that has the spinner in it was drawn
   * first. §6.6: "a pending state before the sweep is required, not optional". The stop path
   * pays the same sweep (its final flush), so it gets the same frame — whichever press
   * (the lit DevTools control, or a picker arming) took it there.
   */
  async function guarded(job: () => Promise<void>, pending: string): Promise<void> {
    if (busy) return
    busy = true
    view.status(pending)
    paint()
    try {
      await job()
    } catch (err: unknown) {
      view.status(`Failed: ${String(err)}`, 'bad')
    } finally {
      busy = false
      paint()
    }
  }

  return {
    async press() {
      if (recording) await guarded(stop, STOPPING)
      else await guarded(start, ARMING)
    },
    async stopForArm() {
      if (!recording) return true
      await guarded(stop, STOPPING)
      // `stop()` only clears `recording` when the page CONFIRMED the discard — so this is
      // the page's answer, not this panel's hope. `false` means the recording may still be
      // live and the picker must not arm over it (STOP_FAILED is already on the line).
      return !recording
    },
    async sync() {
      take(await devtools('devtools-state'))
      paint()
    },
    recording: () => recording,
    async sent() {
      if (!recording) return ''
      // THE REPLY DECIDES, and this is the only `devtools()` call site in the module that used
      // to throw it away. `press()` and `sync()` both run it through `take()`; the deleted
      // `devCard.startOnce()` said the rule outright — "only claim a baseline if the page
      // actually gave one" — and `devtools()` never rejects by contract, so a failure arrives
      // as the `error` variant and looked exactly like success here.
      //
      // WHAT IT COST: the designer presses Build, the `devtools-discard` round trip fails (the
      // page is unloading, in bfcache, or the active tab moved while "Building…" was up), and
      // the panel printed "The DevTools recording ended with this build" while the page kept
      // its session. `panel.ts`'s own `finally { await refreshList() }` then re-synced, the
      // page answered `recording: true`, and the button relit — the status line and the
      // button contradicting each other, with the next auto capture re-reporting the same
      // `21px -> 33px` already in the pull request. R210 clause 4 exists to stop precisely that.
      //
      // `take()` is deliberately not reused: it zeroes the state for ANY unrecognised reply,
      // `error` included, which is the same wrong answer wearing a helper.
      const reply = await devtools('devtools-discard')
      if (reply.kind !== 'discarded') return NOT_ENDED
      recording = false
      captures = 0
      paint()
      return ENDED
    },
  }
}
