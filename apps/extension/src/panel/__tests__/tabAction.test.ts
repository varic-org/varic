import { NO_RECEIVER, NO_TAB } from '../buildAction'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { devtools, failureLine, renewDraft, setOverlay } from '../tabAction'

/**
 * These messages were UNREACHABLE. The content script listened for `overlay-toggle` and the
 * three `devtools-*` kinds from the moment those features were built, and no caller existed —
 * so the entire capture ladder shipped with no way to start it. These tests pin that a panel
 * action actually puts the right message on the wire.
 */
const sendMessage = vi.fn()
const query = vi.fn()
beforeEach(() => {
  sendMessage.mockReset()
  query.mockReset().mockResolvedValue([{ id: 7 }])
  ;(globalThis as unknown as { chrome: unknown }).chrome = { tabs: { query, sendMessage } }
})

describe('arming the overlay', () => {
  it('sends overlay-toggle to the active tab and reports no problem', async () => {
    sendMessage.mockResolvedValue({})
    expect(await setOverlay(true)).toBe('')
    expect(sendMessage).toHaveBeenCalledWith(7, { kind: 'overlay-toggle', on: true })
  })

  it('turning it off sends on:false, not a different message', async () => {
    sendMessage.mockResolvedValue({})
    await setOverlay(false)
    expect(sendMessage).toHaveBeenCalledWith(7, { kind: 'overlay-toggle', on: false })
  })

  it('a tab with no content script is the actionable line, not a rejection', async () => {
    sendMessage.mockRejectedValue(new Error('Could not establish connection.'))
    expect(await setOverlay(true)).toBe(NO_RECEIVER)
  })

  it('no active tab is its own answer', async () => {
    query.mockResolvedValue([])
    expect(await setOverlay(true)).toBe(NO_TAB)
  })
})

describe('devtools recording', () => {
  /**
   * THIS FUNCTION USED TO RETURN A LINE, and these tests used to assert the line. It hands back
   * the reply now: the mode-row control needs the parts the flattening threw away — which of
   * the four verdicts a capture reached, the verdict's body, and the cost note that explains a
   * 780ms frozen page. What the designer READS is decided in devtoolsMode.ts, and asserted
   * there. What is pinned here is the wire: the right message goes out, and every way of
   * failing comes back as something the panel can print rather than as a rejection.
   */
  it('puts the message on the wire and hands the reply straight back', async () => {
    const started = { kind: 'started', message: 'Read 12 of 12.', cost: null, unreadable: 0, total: 12 }
    sendMessage.mockResolvedValue(started)
    expect(await devtools('devtools-start')).toEqual(started)
    expect(sendMessage).toHaveBeenCalledWith(7, { kind: 'devtools-start' })
  })

  it('carries a capture verdict through whole — kind, body and all', async () => {
    const captured = {
      kind: 'captured', verdict: 'blind', headline: 'We could not read', body: 'why',
      action: 'Capture a region', changes: 0, caveats: ['a', 'b'],
    }
    sendMessage.mockResolvedValue(captured)
    expect(await devtools('devtools-capture')).toEqual(captured)
  })

  /**
   * THE QUESTION THAT KEEPS THE BUTTON HONEST. The recording lives in the page; the panel
   * outlives any one page. Without this the mode row would offer Capture on a tab it has never
   * spoken to, and the press would silently take a baseline.
   */
  it('asks the page whether a baseline is being held', async () => {
    sendMessage.mockResolvedValue({ kind: 'state', recording: true, captures: 2 })
    expect(await devtools('devtools-state')).toEqual({ kind: 'state', recording: true, captures: 2 })
    expect(sendMessage).toHaveBeenCalledWith(7, { kind: 'devtools-state' })
  })

  it('a tab with no content script is the error variant, never a rejection', async () => {
    sendMessage.mockRejectedValue(new Error('Could not establish connection.'))
    expect(await devtools('devtools-state')).toEqual({ kind: 'error', error: NO_RECEIVER })
  })

  it('no active tab is its own answer here too', async () => {
    query.mockResolvedValue([])
    expect(await devtools('devtools-start')).toEqual({ kind: 'error', error: NO_TAB })
  })

  /**
   * A CONTENT SCRIPT TOO OLD TO KNOW THE QUESTION resolves `sendMessage` with `undefined`
   * rather than rejecting — it has no listener for the kind, so nothing calls sendResponse.
   * Reading that as "no recording" is what stops the button lighting over a page we cannot
   * actually reach.
   */
  it('an unanswered message is an error, not an undefined the caller must guess about', async () => {
    sendMessage.mockResolvedValue(undefined)
    const reply = await devtools('devtools-state')
    expect(reply.kind).toBe('error')
  })
})

describe('what a failure reads as', () => {
  it('leaves the two sentences we already wrote for a designer alone', () => {
    expect(failureLine(NO_TAB)).toBe(NO_TAB)
    expect(failureLine(NO_RECEIVER)).toBe(NO_RECEIVER)
  })

  it('marks anything that came off an exception as a failure', () => {
    expect(failureLine('capture without a baseline')).toBe('Failed: capture without a baseline')
  })
})

/**
 * "MARK UP THIS PAGE" OVER A SENT SESSION. The panel only ever ASKS — the page owns the
 * draft, decides spent-vs-live (`isSpent`, packetDraft.ts) and answers with the list as it
 * now stands, so the wire is the whole behaviour this side owns.
 */
describe('renewing the draft', () => {
  it('puts draft-renew on the wire and paints from the page`s answer', async () => {
    sendMessage.mockResolvedValue({ kind: 'draft', rows: [], route: 'test.co', origin: 'https://test.co' })
    const view = await renewDraft()
    expect(sendMessage).toHaveBeenCalledWith(7, { kind: 'draft-renew' })
    expect(view.rows).toEqual([])
    expect(view.problem).toBe('')
  })

  it('a tab with no content script is a printable line, never a rejection', async () => {
    sendMessage.mockRejectedValue(new Error('Could not establish connection.'))
    expect((await renewDraft()).problem).toBe(NO_RECEIVER)
  })
})
