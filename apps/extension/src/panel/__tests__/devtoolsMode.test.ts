import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createDevtoolsMode } from '../devtoolsMode'
import type { DevtoolsResult } from '../../types/messages'
import type { PanelView } from '../panelView'

/**
 * The mode row's fifth control, tested where the decisions are: which message one press sends,
 * what the designer reads afterwards, and whether the button is telling the truth about the
 * page it is currently pointed at.
 *
 * `tabAction` is mocked because everything below the wire has its own tests — what is being
 * pinned here is the CHOICE of message, which is the half that produces a silent re-baseline
 * when it is wrong. Capture VERDICTS no longer land here at all: captures happen in the page
 * by themselves (content/devtoolsControl.ts) and speak through the page toast.
 */
vi.mock('../tabAction', () => ({
  devtools: vi.fn(),
  failureLine: (error: string) => (error === 'No active tab.' ? error : `Failed: ${error}`),
}))

const { devtools } = await import('../tabAction')
const sent = vi.mocked(devtools)

interface Painted {
  recording: boolean
  captures: number
  busy: boolean
  pressed: boolean
}

function harness() {
  const painted: Painted[] = []
  const lines: [string, string | undefined][] = []
  const refreshed: number[] = []
  const view = {
    devMode: (state: Painted) => painted.push({ ...state }),
    status: (line: string, tone?: 'bad') => lines.push([line, tone]),
  } as unknown as PanelView
  const mode = createDevtoolsMode(view, async () => {
    refreshed.push(lines.length)
  })
  return { mode, painted, lines, refreshed, last: () => lines[lines.length - 1] }
}

const STARTED: DevtoolsResult = {
  kind: 'started',
  message: 'We read all 12 stylesheets on this page.',
  cost: null,
  unreadable: 0,
  total: 12,
}

const CAPTURED: DevtoolsResult = {
  kind: 'captured', verdict: 'changes', headline: 'Captured 1 change.', body: 'b',
  action: null, changes: 1, caveats: [],
}

/** A sweep that could see and found nothing — still `captured` by kind, but not a capture. */
const SWEPT_NOTHING: DevtoolsResult = {
  kind: 'captured', verdict: 'nothing_changed', headline: 'Nothing changed.', body: 'b',
  action: null, changes: 0, caveats: [],
}

/** A sweep that could not see at all — its empty diff is a blind spot, not an answer. */
const SWEPT_BLIND: DevtoolsResult = {
  kind: 'captured', verdict: 'blind', headline: "We could not read this page's CSS at all.",
  body: 'b', action: 'Capture a region', changes: 0, caveats: [],
}

beforeEach(() => {
  sent.mockReset()
})

describe('one button, two meanings', () => {
  it('takes the baseline on the first press, and says capture is now automatic', async () => {
    const { mode, last } = harness()
    sent.mockResolvedValue(STARTED)
    await mode.press()
    expect(sent).toHaveBeenCalledWith('devtools-start')
    expect(last()[0]).toContain('changes are captured automatically')
    // Both ways out, and no Stop verb: the control is a toggle, so the way to finish is the
    // lit control itself or any other tool — the line teaches the grammar the face cannot.
    expect(last()[0]).toContain('Click DevTools again, or pick any other tool')
  })

  /**
   * THE SECOND PRESS MEANS STOP — with captures automatic, stop is the only job a second
   * press has left. It FLUSHES FIRST: an
   * edit made moments before the press is still inside the auto capture's ~1s debounce, and
   * ending the recording without one last capture would drop it — the R5 sin. Then the same
   * `devtools-discard` the Build path uses. Never a second `devtools-start`: L5 still holds.
   */
  it('the second press flushes one final capture, then discards — in that order', async () => {
    const { mode } = harness()
    sent.mockResolvedValueOnce(STARTED)
    await mode.press()
    sent.mockResolvedValueOnce(CAPTURED)
    sent.mockResolvedValueOnce({ kind: 'discarded' })
    await mode.press()
    expect(sent.mock.calls.map((c) => c[0])).toEqual([
      'devtools-start',
      'devtools-capture',
      'devtools-discard',
    ])
  })

  it('after a stop, the NEXT press starts a fresh recording', async () => {
    const { mode, painted } = harness()
    sent.mockResolvedValueOnce(STARTED)
    await mode.press()
    sent.mockResolvedValueOnce(CAPTURED)
    sent.mockResolvedValueOnce({ kind: 'discarded' })
    await mode.press()
    expect(painted[painted.length - 1]).toEqual({
      recording: false, captures: 0, busy: false, pressed: false,
    })
    sent.mockResolvedValueOnce(STARTED)
    await mode.press()
    expect(sent.mock.calls[3][0]).toBe('devtools-start')
  })

  it('says the recording stopped, and that the captures stay', async () => {
    const { mode, last } = harness()
    sent.mockResolvedValueOnce(STARTED)
    await mode.press()
    sent.mockResolvedValueOnce(CAPTURED)
    sent.mockResolvedValueOnce({ kind: 'discarded' })
    await mode.press()
    expect(last()[0]).toContain('Recording stopped')
    expect(last()[0]).toContain('stay in the list')
    expect(last()[1]).toBeUndefined()
  })

  /**
   * THE STOPPED LINE DOES NOT PROMISE ROWS THAT ARE NOT THERE. "Your captured changes stay
   * in the list" over a session that captured nothing sends the designer hunting for rows
   * that do not exist. The count is read at stop time — flush folded in, before the zeroing
   * and before refreshList's sync re-reads a page that has just discarded — and a flush whose
   * sweep found nothing (`changes: 0`) is a sweep, not a capture, so it does not count.
   */
  it('says nothing was captured when the whole session, final flush included, changed nothing', async () => {
    const { mode, last } = harness()
    sent.mockResolvedValueOnce(STARTED)
    await mode.press()
    sent.mockResolvedValueOnce(SWEPT_NOTHING)
    sent.mockResolvedValueOnce({ kind: 'discarded' })
    await mode.press()
    expect(last()[0]).toBe('Recording stopped — nothing changed, so nothing was captured.')
    expect(last()[1]).toBeUndefined()
  })

  it('keeps the kept-changes line for earlier captures even when the flush finds nothing', async () => {
    const { mode, last } = harness()
    // The auto captures never message this panel — the count arrives via sync, so the mirror
    // at stop time is what the last sync said plus whatever the flush itself landed.
    sent.mockResolvedValueOnce({ kind: 'state', recording: true, captures: 2 })
    await mode.sync()
    sent.mockResolvedValueOnce(SWEPT_NOTHING)
    sent.mockResolvedValueOnce({ kind: 'discarded' })
    await mode.press()
    expect(last()[0]).toContain('your captured changes stay in the list')
  })

  /**
   * A FLUSH THAT NEVER ANSWERED GETS NO VOTE ON THE COUNT. take() zeroes the mirror for an
   * `error` reply — right for the recording state, wrong as "did this session capture
   * anything?": the rows the recording already landed survive the discard, and the page's
   * discard() confirms even over a dead session. Repro this guards: record, a capture lands,
   * hard-navigate, click the still-lit control before the re-sync — the flush hits a fresh
   * content script and errors, but "nothing was captured" over surviving rows is a lie.
   */
  it('keeps the kept-changes line when the flush errors but earlier captures exist', async () => {
    const { mode, last } = harness()
    sent.mockResolvedValueOnce({ kind: 'state', recording: true, captures: 2 })
    await mode.sync()
    sent.mockResolvedValueOnce({ kind: 'error', error: 'capture without a baseline' })
    sent.mockResolvedValueOnce({ kind: 'discarded' })
    await mode.press()
    expect(last()[0]).toContain('your captured changes stay in the list')
    expect(last()[1]).toBeUndefined()
  })

  it('still says nothing was captured when the flush errors over a session that had none', async () => {
    const { mode, last } = harness()
    sent.mockResolvedValueOnce(STARTED)
    await mode.press()
    sent.mockResolvedValueOnce({ kind: 'error', error: 'capture without a baseline' })
    sent.mockResolvedValueOnce({ kind: 'discarded' })
    await mode.press()
    expect(last()[0]).toBe('Recording stopped — nothing changed, so nothing was captured.')
  })

  /**
   * A BLIND ZERO IS NOT "NOTHING CHANGED". `blind` and `invisible_route` mean the sweep could
   * not see (captureVerdict.ts) — the one verdict entitled to claim nothing changed is
   * `nothing_changed`. The stopped line hands the verdict's own headline through instead, in
   * the tone the toast already gives both failure verdicts.
   */
  it('surfaces the blind verdict instead of claiming nothing changed', async () => {
    const { mode, last } = harness()
    sent.mockResolvedValueOnce(STARTED)
    await mode.press()
    sent.mockResolvedValueOnce(SWEPT_BLIND)
    sent.mockResolvedValueOnce({ kind: 'discarded' })
    await mode.press()
    expect(last()[0]).toBe("Recording stopped — We could not read this page's CSS at all.")
    expect(last()[1]).toBe('bad')
  })

  /**
   * A STOP THE PAGE NEVER CONFIRMED IS NOT CLAIMED AS ONE — the same honesty rule `sent()`
   * learned (R210 clause 4). The re-sync corrects the button; the line must not say "ended".
   */
  it('does not claim the stop when the page never answered the discard', async () => {
    const { mode, last } = harness()
    sent.mockResolvedValueOnce(STARTED)
    await mode.press()
    sent.mockResolvedValueOnce(CAPTURED)
    sent.mockResolvedValueOnce({ kind: 'error', error: 'This page did not answer.' })
    await mode.press()
    expect(last()[0]).toContain('could not be stopped')
    expect(last()[1]).toBe('bad')
  })
})

/**
 * REQUIRED, NOT OPTIONAL (§6.6). The sweep blocks the customer's main thread for 107.6ms and
 * 782.6ms at 6x CPU. The panel is a separate document, so its spinner genuinely animates
 * through that freeze — but only if the pending frame was painted BEFORE the message went.
 * The stop press pays the same sweep (its final flush), so it owes the same frame.
 */
describe('the pending frame', () => {
  it('is painted, with its line, before the message that freezes the page', async () => {
    const { mode, painted, lines } = harness()
    let atSend: Painted | undefined
    let lineAtSend: string | undefined
    sent.mockImplementation(async () => {
      atSend = painted[painted.length - 1]
      lineAtSend = lines[lines.length - 1]?.[0]
      return STARTED
    })
    await mode.press()
    expect(atSend).toEqual({ recording: false, captures: 0, busy: true, pressed: false })
    expect(lineAtSend).toBe('Taking a baseline — this page will not respond while we read its CSS.')
  })

  it('says which sweep is running — the stop press announces its final look', async () => {
    const { mode, lines } = harness()
    sent.mockResolvedValueOnce(STARTED)
    await mode.press()
    sent.mockResolvedValueOnce(CAPTURED)
    sent.mockResolvedValueOnce({ kind: 'discarded' })
    await mode.press()
    expect(lines.map((l) => l[0])).toContain('Stopping — taking one last look at what changed…')
  })

  it('refuses a second press while one is in flight', async () => {
    const { mode } = harness()
    sent.mockResolvedValue(STARTED)
    const first = mode.press()
    await mode.press()
    await first
    expect(sent).toHaveBeenCalledTimes(1)
  })
})

describe('what the designer reads', () => {
  /**
   * AN UNEXPLAINED 780ms FREEZE READS AS A BROKEN PAGE. The bridge has returned this sentence
   * since the day the baseline was measured, and nothing printed it. It is null under 250ms.
   */
  it('explains an expensive baseline, and stays quiet about a cheap one', async () => {
    const { mode, last } = harness()
    sent.mockResolvedValue({ ...STARTED, cost: 'This page has 41,208 CSS declarations, so the baseline took 780ms.' })
    await mode.press()
    expect(last()[0]).toContain('41,208 CSS declarations')

    const cheap = harness()
    sent.mockResolvedValue(STARTED)
    await cheap.mode.press()
    expect(cheap.last()[0]).not.toContain('declarations')
  })

  /**
   * THE LIST FIRST, THE VERDICT LAST. `refreshList` writes "2 changes ready to build." on this
   * same line whenever the mark count moves, so a line written before it was overwritten by
   * the count every single time.
   */
  it('writes its line AFTER the list refresh that would otherwise overwrite it', async () => {
    const { mode, lines, refreshed } = harness()
    sent.mockResolvedValue(STARTED)
    await mode.press()
    expect(refreshed[0]).toBeLessThan(lines.length)
  })
})

/**
 * ONE ACTIVE THING AT A TIME, overriding the round-2 passive recorder: if DevTools is
 * selected, no other picker may read selected. The pressed state
 * is exactly `recording` — a recording and an armed picker can no longer coexist, so there
 * is no armed slot to yield to and no repaint that could move it.
 */
describe('the pressed state', () => {
  it('lights while recording', async () => {
    const { mode, painted } = harness()
    sent.mockResolvedValue(STARTED)
    await mode.press()
    expect(painted[painted.length - 1].pressed).toBe(true)
  })

  it('never reads pressed while idle', async () => {
    const { mode, painted } = harness()
    sent.mockResolvedValue({ kind: 'state', recording: false, captures: 0 })
    await mode.sync()
    expect(painted[painted.length - 1].pressed).toBe(false)
  })
})

/**
 * THE OTHER HALF OF EXCLUSIVITY: a picker press while a recording is on stops the recording
 * FIRST — the SAME stop path the deactivating press takes, so the final flush is not optional. An
 * edit made moments before the press is still inside the auto capture's ~1s debounce, and
 * arming without the flush would drop it — work the designer watched themselves do (R5).
 */
describe('stopForArm — a picker press ends the recording first', () => {
  it('runs the deactivating press`s own path: flush, then discard, then true', async () => {
    const { mode, painted } = harness()
    sent.mockResolvedValueOnce(STARTED)
    await mode.press()
    sent.mockResolvedValueOnce(CAPTURED)
    sent.mockResolvedValueOnce({ kind: 'discarded' })
    expect(await mode.stopForArm()).toBe(true)
    expect(sent.mock.calls.map((c) => c[0])).toEqual([
      'devtools-start',
      'devtools-capture',
      'devtools-discard',
    ])
    expect(painted[painted.length - 1]).toEqual({
      recording: false, captures: 0, busy: false, pressed: false,
    })
  })

  it('sends nothing and answers true when no recording is on — the arm just proceeds', async () => {
    const { mode } = harness()
    expect(await mode.stopForArm()).toBe(true)
    expect(sent).not.toHaveBeenCalled()
  })

  it('answers false when the page never confirmed the stop — the picker must not arm', async () => {
    const { mode, last } = harness()
    sent.mockResolvedValueOnce(STARTED)
    await mode.press()
    sent.mockResolvedValueOnce(CAPTURED)
    sent.mockResolvedValueOnce({ kind: 'error', error: 'This page did not answer.' })
    expect(await mode.stopForArm()).toBe(false)
    expect(last()[0]).toContain('could not be stopped')
    expect(last()[1]).toBe('bad')
    expect(mode.recording()).toBe(true)
  })

  it('pays the same pending frame the deactivating press pays — the flush is the same sweep', async () => {
    const { mode, lines } = harness()
    sent.mockResolvedValueOnce(STARTED)
    await mode.press()
    sent.mockResolvedValueOnce(CAPTURED)
    sent.mockResolvedValueOnce({ kind: 'discarded' })
    await mode.stopForArm()
    expect(lines.map((l) => l[0])).toContain('Stopping — taking one last look at what changed…')
  })
})

describe('the button does not lie about the page it is pointed at', () => {
  /**
   * A panel outlives any one document: switching tabs re-points it at a page it has never
   * spoken to. A lit Stop over a page with no recording is the one lie this control cannot
   * afford — the press that followed would take a baseline the designer did not ask for.
   */
  it('takes the page`s answer over its own memory', async () => {
    const { mode, painted } = harness()
    sent.mockResolvedValue(STARTED)
    await mode.press()
    expect(painted[painted.length - 1].recording).toBe(true)

    sent.mockResolvedValue({ kind: 'state', recording: false, captures: 0 })
    await mode.sync()
    expect(painted[painted.length - 1]).toEqual({
      recording: false, captures: 0, busy: false, pressed: false,
    })
  })

  it('lights up for a page that was already recording before this panel looked', async () => {
    const { mode, painted } = harness()
    sent.mockResolvedValue({ kind: 'state', recording: true, captures: 3 })
    await mode.sync()
    expect(painted[painted.length - 1]).toEqual({
      recording: true, captures: 3, busy: false, pressed: true,
    })
  })

  it('never writes the status line while syncing — a 5s poll must not narrate', async () => {
    const { mode, lines } = harness()
    sent.mockResolvedValue({ kind: 'state', recording: true, captures: 1 })
    await mode.sync()
    expect(lines).toEqual([])
  })

  /**
   * A FAILED START RETURNS TO IDLE. A lit button over a baseline that was never taken offers a
   * Stop that must fail, and the truth is one sync away in either direction.
   */
  it('returns to idle when the press failed', async () => {
    const { mode, painted, last } = harness()
    sent.mockResolvedValue({ kind: 'error', error: 'No active tab.' })
    await mode.press()
    expect(painted[painted.length - 1].recording).toBe(false)
    expect(last()).toEqual(['No active tab.', 'bad'])
  })
})

/**
 * L6: A SENT BUILD ENDS THE RECORDING. The page still carries the designer's tweaks and so does
 * the pull request, so a capture after this would re-report `16 -> 24` on top of a PR that
 * already has it.
 */
describe('a sent build', () => {
  it('discards the recording and says so, rather than changing state silently', async () => {
    const { mode, painted } = harness()
    sent.mockResolvedValue(STARTED)
    await mode.press()
    sent.mockReset()
    sent.mockResolvedValue({ kind: 'discarded' })

    const clause = await mode.sent()
    expect(sent).toHaveBeenCalledWith('devtools-discard')
    expect(clause).toContain('recording ended with this build')
    expect(painted[painted.length - 1]).toEqual({
      recording: false, captures: 0, busy: false, pressed: false,
    })
  })

  it('says nothing, and sends nothing, when no recording was being held', async () => {
    const { mode } = harness()
    expect(await mode.sent()).toBe('')
    expect(sent).not.toHaveBeenCalled()
  })

  /**
   * A DISCARD THAT NEVER LANDED MUST NOT BE CLAIMED AS ONE.
   *
   * `devtools()` never rejects by contract — its docstring says a transport failure "comes
   * back as the `error` variant rather than as a rejection … the panel must always have
   * something to print" — so NO_TAB, NO_RECEIVER and a tab that answers `undefined` all
   * arrive here looking exactly like success. `sent()` threw the reply away and flipped the
   * state regardless, so the panel printed "the recording ended with this build" while the
   * page still held its session. `panel.ts` then re-synced, the page said `recording: true`,
   * and the button relit: the status line and the button contradicting each other, and the
   * next capture re-reporting a diff already in the pull request. R210 clause 4.
   */
  it('does not claim the recording ended when the page never answered', async () => {
    const { mode, painted } = harness()
    sent.mockResolvedValue(STARTED)
    await mode.press()
    painted.length = 0
    sent.mockReset()
    sent.mockResolvedValue({ kind: 'error', error: 'This page did not answer.' })

    const clause = await mode.sent()
    expect(clause).not.toContain('recording ended with this build')
    expect(clause).toContain('could not be ended')
    // NOT repainted as ended either: the page is the authority on whether it holds a session,
    // and a panel that zeroes its own copy is contradicted by the very next `sync()`.
    expect(painted).toEqual([])
  })

  it('treats every transport failure the same way, not just the tab-less one', async () => {
    for (const error of ['No tab.', 'Could not establish connection.', 'This page did not answer.'])
      {
      const { mode } = harness()
      sent.mockResolvedValue(STARTED)
      await mode.press()
      sent.mockReset()
      sent.mockResolvedValue({ kind: 'error', error })

      expect(await mode.sent()).toContain('could not be ended')
    }
  })
})
