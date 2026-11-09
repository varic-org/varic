import { createAutoCapture } from '../devtools/autoCapture'
import { observeStyleAttributes, sheetCheckFor } from '../devtools/changeSignal'
import type { AutoCapture, AutoCaptureDeps } from '../devtools/autoCapture'
import type { DevtoolsBridge } from '../devtools/devtoolsBridge'
import type { DevtoolsResult } from '../types/messages'
import type { PacketDraft } from '../packet/packetDraft'
import type { VerdictKind } from '../devtools/captureVerdict'

/**
 * The content script's DevTools surface: start, capture, discard, state — plus the rule that
 * once a recording is on, CAPTURES HAPPEN BY THEMSELVES rather than needing a second press.
 *
 * THE PRESS IS STILL THE OPT-IN. `start()` runs only from the panel's button — the sweep that
 * freezes the page uninvited was removed on 2026-08-26 and stays removed. What starts WITH the
 * recording is the watcher (`autoCapture.ts` decides when, `changeSignal.ts` decides how it
 * notices), and `discard()` — the Build path and the panel's deactivating press both end there — takes
 * the watcher down with the baseline.
 *
 * SPLIT OUT OF contentScript.ts, which is the wiring file and sits against the 500-line
 * ceiling. Everything here takes its environment through `init`, so devtoolsControl.test.ts
 * can drive a whole recording lifecycle with a fake bridge and a hand clock — which the
 * DOM-and-chrome-bound contentScript can never offer.
 */

export interface DevtoolsControlInit {
  bridge: DevtoolsBridge
  /** The draft funnel every mark goes through — auto captures land like any other mark. */
  markingOn(): PacketDraft
  /** The draft-changed broadcast, so an open panel repaints without a press. */
  announce(): void
  onToast(message: string): void
  /** Signal seams, injectable for tests; contentScript takes the defaults. */
  observe?(signal: () => void): () => void
  sheetCheck?(declarationCount: number): (() => boolean) | null
  timers?: Pick<AutoCaptureDeps, 'debounceMs' | 'maxWaitMs' | 'cooldownMs' | 'pollMs' | 'now' | 'schedule' | 'cancel'>
}

export interface DevtoolsControl {
  start(): Promise<DevtoolsResult>
  capture(): Promise<DevtoolsResult>
  discard(): DevtoolsResult
  state(): DevtoolsResult
  /**
   * ONE ACTIVE THING AT A TIME: arming a picker while a recording is on ends the recording —
   * flush first, so an edit still inside the auto capture's debounce window is not dropped,
   * then the same discard every other stop takes. THE FLUSH RESULT DECIDES NOTHING: a flush
   * that errored (the baseline died mid-press) is still a stop. Resolves whether a recording
   * was ended, and either way none is left — the arm that follows can never land over a live
   * recording, whatever the panel believed.
   */
  stopIfRecording(): Promise<boolean>
}

/** The two verdicts that mean "this capture could not see" — their body travels to the toast. */
const FAILED: VerdictKind[] = ['blind', 'invisible_route']

export function createDevtoolsControl(init: DevtoolsControlInit): DevtoolsControl {
  const { bridge } = init
  let auto: AutoCapture | null = null
  /**
   * CAPTURES ARE SERIALIZED. `runCapture` mutates the session's supersede map, so an auto
   * capture and the panel's final flush racing each other could both read the same "current
   * entry" and neither supersede the other — the stacking §6.4 forbids, produced by timing.
   */
  let chain: Promise<unknown> = Promise.resolve()

  function enqueue<T>(job: () => Promise<T>): Promise<T> {
    const next = chain.then(job, job)
    chain = next.catch(() => undefined)
    return next
  }

  async function captureOnce(auto_run: boolean): Promise<DevtoolsResult> {
    const outcome = await bridge.capture(init.markingOn())
    const failed = FAILED.includes(outcome.verdict.kind)
    // AN AUTO CAPTURE DOES NOT NARRATE A NON-EVENT. A page whose own scripts touch inline
    // styles can trigger sweeps that find nothing; toasting "Nothing changed." on each would
    // teach the designer to ignore the toasts that matter. A capture that LANDED something
    // says so, and a capture that could not see says so with its body — that steering has no
    // other channel now that no panel press produces it.
    if (!auto_run || outcome.changes.length > 0 || failed) {
      init.onToast(
        failed ? `${outcome.verdict.headline} ${outcome.verdict.body}` : outcome.verdict.headline,
      )
    }
    init.announce()
    return {
      kind: 'captured',
      verdict: outcome.verdict.kind,
      headline: outcome.verdict.headline,
      body: outcome.verdict.body,
      action: outcome.verdict.action,
      changes: outcome.changes.length,
      caveats: outcome.verdict.caveats,
    }
  }

  function watch(declarationCount: number): void {
    if (auto !== null) return // a second start over a held baseline — already watching
    auto = createAutoCapture({
      // Errors are swallowed HERE, not in autoCapture: a capture that throws (the baseline
      // was discarded mid-flight, a CSSOM read failed) must not take the scheduler down,
      // and the panel's own channels already report anything a press caused.
      capture: () => enqueue(() => captureOnce(true)).then(() => undefined, () => undefined),
      observe: init.observe ?? ((signal) => observeStyleAttributes({}, signal)),
      checkSheets: (init.sheetCheck ?? sheetCheckFor)(declarationCount),
      ...(init.timers ?? {}),
    })
    auto.start()
  }

  /** The one teardown, shared by discard and stopIfRecording — see discard() for the rule. */
  function discardNow(): DevtoolsResult {
    auto?.stop()
    auto = null
    bridge.discard()
    return { kind: 'discarded' }
  }

  return {
    async start() {
      const report = await bridge.start()
      init.onToast(report.message)
      watch(report.declaration_count)
      return {
        kind: 'started',
        message: report.message,
        cost: report.cost,
        unreadable: report.unreadable,
        total: report.total,
      }
    },
    capture: () => enqueue(() => captureOnce(false)),
    discard() {
      // The watcher dies WITH the baseline, whichever path ended it — Build's discard, the
      // panel's Stop, or a picker arming. An observer left running would capture into a
      // session that no longer exists (bridge.capture throws) on every later edit, forever.
      return discardNow()
    },
    async stopIfRecording() {
      if (!bridge.isRecording()) return false
      // The flush goes through the same serialized queue every capture does, so it cannot
      // race an auto capture already in flight into the double-supersede §6.4 forbids.
      await enqueue(() => captureOnce(false)).then(() => undefined, () => undefined)
      discardNow()
      return true
    },
    state: () => ({ kind: 'state', recording: bridge.isRecording(), captures: bridge.captures() }),
  }
}
