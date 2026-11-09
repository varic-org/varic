import { takeBaseline } from './baseline'
import type { Baseline, BaselineDeps } from './baseline'
import type { StylingSystem } from './stylingSystem'

/**
 * One recording, one baseline, for as long as the designer keeps tweaking.
 *
 * §6.4 IS THIS FILE. The baseline is `readonly` and is never replaced by a capture, because
 * always diffing against the ORIGINAL is the difference between a packet that says
 * `16 -> 24` and a packet that says `16 -> 20`, `20 -> 24`, `24 -> 22` — three commits that
 * partly undo each other, from a designer who made one decision.
 *
 * `entries` is the other half of the same rule: signature -> the entry currently representing
 * that change, so the next capture can supersede it rather than appending beside it.
 */

export interface RecordingSession {
  /** THE ORIGINAL. Never reassigned. Every capture diffs against this. */
  readonly baseline: Baseline
  /**
   * Which styling system the project uses (§6.7). Nothing plumbs this yet — see the seam
   * described in `stylingSystem.ts` — so it defaults to `'unknown'`, which steers on the
   * evidence in hand rather than assuming a system.
   */
  readonly styling_system: StylingSystem
  /** change signature -> entry_id of the entry that currently represents it. */
  readonly entries: Map<string, string>
  /** Captures that LANDED changes — `captureRun` does not count a sweep that found nothing. */
  captures: number
}

export interface StartOptions extends BaselineDeps {
  styling_system?: StylingSystem
}

export async function startRecording(
  onPending: (message: string) => void,
  options: StartOptions = {},
): Promise<RecordingSession> {
  const baseline = await takeBaseline(onPending, options)
  return {
    baseline,
    styling_system: options.styling_system ?? 'unknown',
    entries: new Map(),
    captures: 0,
  }
}

/** `rule||<sheet>||<selector>||<ordinal>` or `inline||<selector>`. Stable across captures. */
export function ruleSignature(key: string): string {
  return `rule||${key}`
}

export function inlineSignature(selector: string): string {
  return `inline||${selector}`
}
