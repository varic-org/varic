import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createDevtoolsBridge } from '../devtoolsBridge'
import type { RecordingSession } from '../recordingSession'

/**
 * L5: A BASELINE IS NEVER RE-TAKEN WHILE ONE IS ALIVE.
 *
 * `start()` did `session = recording` unconditionally. Under the DevTools card that was only
 * reachable after pressing Discard, so a second Start was a deliberate act. Under the mode-row
 * button it is ONE PRESS from a page the designer has already been tweaking — and the panel's
 * idea of whether a baseline exists travels over a message that a tab switch can make stale.
 *
 * What a silent re-baseline costs: every later capture diffs against the TWEAKED page instead
 * of against the original, so one decision — `16 -> 24` — arrives in the packet as `16 -> 20`,
 * `20 -> 24`, `24 -> 22`. Three commits that partly undo each other. That is the exact packet
 * `recordingSession.ts` exists to prevent, and nothing pinned it until this file.
 *
 * MOCKED AT `startRecording` rather than driven through a fake CSSOM: what is under test is
 * whether the bridge asks for a second baseline at all, and counting the calls says that
 * directly. A fixture page would only let us infer it from the diff.
 */
vi.mock('../recordingSession', () => ({
  startRecording: vi.fn(),
  ruleSignature: (key: string) => `rule||${key}`,
  inlineSignature: (selector: string) => `inline||${selector}`,
}))

const { startRecording } = await import('../recordingSession')
const taken = vi.mocked(startRecording)

/** Only the slice `start()` reads back out of a session to build its report. */
function fakeSession(before: string, declarations: number): RecordingSession {
  return {
    baseline: {
      readability: { before, after: '', unreadable: 0, total: 4, level: 'all' },
      sheets: { declaration_count: declarations },
      ms: 0,
    },
    styling_system: 'unknown',
    entries: new Map(),
    captures: 0,
  } as unknown as RecordingSession
}

beforeEach(() => {
  taken.mockReset()
})

describe('taking a baseline', () => {
  it('takes one when none is being held', async () => {
    taken.mockResolvedValue(fakeSession('Read all 4 stylesheets.', 900))
    const bridge = createDevtoolsBridge({ onPending: () => {} })
    expect(bridge.isRecording()).toBe(false)

    const report = await bridge.start()
    expect(taken).toHaveBeenCalledTimes(1)
    expect(report.message).toBe('Read all 4 stylesheets.')
    expect(bridge.isRecording()).toBe(true)
  })

  it('does NOT take a second one while the first is alive — it re-reports the first', async () => {
    taken.mockResolvedValueOnce(fakeSession('the original', 900))
    taken.mockResolvedValueOnce(fakeSession('a page already tweaked', 950))
    const bridge = createDevtoolsBridge({ onPending: () => {} })

    const first = await bridge.start()
    const second = await bridge.start()
    const third = await bridge.start()

    // The count is the assertion that matters: the sweep is what overwrites the original.
    expect(taken).toHaveBeenCalledTimes(1)
    // And the report is the HELD baseline's, not the second fixture's — so a panel that pressed
    // twice is told about the baseline it actually has.
    expect(first.message).toBe('the original')
    expect(second).toEqual(first)
    expect(third).toEqual(first)
    expect(second.declaration_count).toBe(900)
  })

  it('takes a fresh one once the recording has been discarded', async () => {
    taken.mockResolvedValue(fakeSession('the original', 900))
    const bridge = createDevtoolsBridge({ onPending: () => {} })
    await bridge.start()

    // The only way back to a new baseline, and it is not reachable from the mode row — a sent
    // build fires it (L6), and nothing else does.
    bridge.discard()
    expect(bridge.isRecording()).toBe(false)
    await bridge.start()
    expect(taken).toHaveBeenCalledTimes(2)
  })

  it('reports the capture count the panel keeps its button honest with', async () => {
    const session = fakeSession('the original', 900)
    taken.mockResolvedValue(session)
    const bridge = createDevtoolsBridge({ onPending: () => {} })
    expect(bridge.captures()).toBe(0)

    await bridge.start()
    // `runCapture` increments this on the session; the bridge only has to surface it.
    session.captures = 2
    expect(bridge.captures()).toBe(2)
    bridge.discard()
    expect(bridge.captures()).toBe(0)
  })
})
