import { costNote } from './baseline'
import { runCapture } from './captureRun'
import { startRecording } from './recordingSession'
import type { CaptureOutcome } from './captureRun'
import type { PacketDraft } from '../packet/packetDraft'
import type { RecordingSession } from './recordingSession'
import type { StylingSystem } from './stylingSystem'
import type { ViewportSample } from './pixelDiff'

/**
 * The content script's whole surface onto DevTools capture: Start, Capture, Discard.
 *
 * It holds ONE session per recording, and holding it here rather than in the panel is what
 * makes §6.4 true — the panel is a popup that closes the moment the designer clicks into
 * DevTools, and a baseline that dies with the popup would silently become "diff against the
 * last capture", which is exactly the behaviour §6.4 forbids.
 *
 * It imports nothing from `src/background/`: this file runs inside the customer's page.
 */

export interface DevtoolsBridge {
  start(): Promise<StartReport>
  capture(draft: PacketDraft): Promise<CaptureOutcome>
  discard(): void
  isRecording(): boolean
  /**
   * How many captures have LANDED changes against the baseline being held — not how many
   * sweeps ran (`captureRun` skips the no-op ones). 0 with no recording. The panel reads
   * this as "rows the recording put in the list", and says so on the stopped line.
   */
  captures(): number
}

export interface StartReport {
  /** What the designer is told before they go and tweak: how much CSS we could read. */
  message: string
  /** The cost line, when the sweep was slow enough for it to be worth explaining. Else null. */
  cost: string | null
  unreadable: number
  total: number
  declaration_count: number
}

export interface BridgeInit {
  onPending(message: string): void
  /**
   * §6.7's seam. Nothing feeds it yet — Varic knows each project's styling system from the
   * rulebook, and no message on the content-script protocol carries it here. Until one does,
   * this returns `'unknown'` and the steering defaults to safe.
   */
  stylingSystem?(): StylingSystem
  exclude?(): Element | null
  /**
   * The viewport screenshot for §2's pixel witness, taken at Start and again at Capture.
   * Injected because taking it means hiding the overlay first, and the overlay is the content
   * script's business rather than this module's. Absent (or resolving null) degrades the
   * witness to element geometry, which is a stated outcome, not a failure.
   */
  shot?(): Promise<ViewportSample | null>
}

export function createDevtoolsBridge(init: BridgeInit): DevtoolsBridge {
  let session: RecordingSession | null = null

  function reportOn(recording: RecordingSession): StartReport {
    return {
      message: recording.baseline.readability.before,
      cost: costNote(recording.baseline),
      unreadable: recording.baseline.readability.unreadable,
      total: recording.baseline.readability.total,
      declaration_count: recording.baseline.sheets.declaration_count,
    }
  }

  return {
    /**
     * Take the baseline — UNLESS ONE IS ALREADY BEING HELD, in which case hand back the one we
     * have and touch nothing.
     *
     * THIS GUARD IS §6.4. Without it `session = recording` overwrites the ORIGINAL with a
     * snapshot of an already-tweaked page, and every later capture diffs against the tweaks
     * instead of against the start — which is precisely the `16 -> 20`, `20 -> 24`, `24 -> 22`
     * packet `recordingSession.ts` exists to prevent: three commits that partly undo each
     * other, from a designer who made one decision.
     *
     * It was survivable while a Discard button stood between the two Starts. It is not
     * survivable now: the mode-row control is one press from here, the panel's idea of whether
     * a baseline exists comes over a message that a tab switch can make stale, and a re-arm is
     * silent — nothing on screen would say the "from" values had just been rewritten.
     *
     * Re-reporting the held baseline rather than throwing is deliberate: the caller asked "get
     * me into a recording state", and it already is in one. The answer is the same either way.
     */
    async start(): Promise<StartReport> {
      if (session !== null) return reportOn(session)
      session = await startRecording(init.onPending, {
        styling_system: init.stylingSystem?.() ?? 'unknown',
        shot: init.shot,
      })
      return reportOn(session)
    },
    async capture(draft: PacketDraft): Promise<CaptureOutcome> {
      if (session === null) throw new Error('capture without a baseline')
      return runCapture(session, draft, init.onPending, {
        exclude: init.exclude?.() ?? null,
        shot: init.shot,
      })
    },
    discard(): void {
      session = null
    },
    isRecording: () => session !== null,
    captures: () => session?.captures ?? 0,
  }
}
