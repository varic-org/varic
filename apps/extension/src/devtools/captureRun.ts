import { CAPTURE_PENDING_MESSAGE, takeBaseline } from './baseline'
import { addDevtoolsEntry, addRevertedEntry } from './devtoolsEntry'
import { blastRadiusOf } from './blastRadius'
import { captureTarget } from '../capture/targetCapture'
import { diffInline, diffSheets } from './sheetDiff'
import { inlineSignature, ruleSignature } from './recordingSession'
import { scopeSignalOf } from './scopeSignal'
import { selectorPathOf } from './elementSignature'
import { steerFor } from './stylingSystem'
import { verdictFor } from './captureVerdict'
import { witness } from './pixelWitness'
import type { BaselineDeps } from './baseline'
import type { CaptureVerdict } from './captureVerdict'
import type { PacketDraft } from '../packet/packetDraft'
import type { PacketEntry } from '../types/packet'
import type { PixelWitness } from './pixelWitness'
import type { ReadabilityReport } from './readabilityReport'
import type { RecordingSession } from './recordingSession'

/**
 * Capture: take a second state, diff it against the ORIGINAL baseline, and turn every surviving
 * difference into one entry.
 *
 * The order here is the cost model (§6.6, measured). Diff the sheets FIRST, then query only the
 * selectors that changed. There is no full-tree `getComputedStyle` sweep and there must never be
 * one: that is 150ms-3s of blocked main thread on somebody else's page.
 */

export interface CaptureDeps extends BaselineDeps {
  /** Our own overlay host, so the extension's UI never appears in its own blast radius. */
  exclude?: Element | null
}

export interface CaptureOutcome {
  verdict: CaptureVerdict
  /** Entries added by THIS capture, tombstones included. */
  entries: PacketEntry[]
  /** Entries representing a live change — tombstones excluded. What the panel lists. */
  changes: PacketEntry[]
  readability: ReadabilityReport
  witness: PixelWitness
  reformatted: number
  ms: number
}

export async function runCapture(
  session: RecordingSession,
  draft: PacketDraft,
  onPending: (message: string) => void,
  deps: CaptureDeps = {},
): Promise<CaptureOutcome> {
  const after = await takeBaseline(onPending, { ...deps, message: CAPTURE_PENDING_MESSAGE })
  const view = deps.view ?? window

  const sheetDiff = diffSheets(session.baseline.sheets, after.sheets)
  const inlineDiff = diffInline(session.baseline.inline, after.inline)

  const entries: PacketEntry[] = []
  const changes: PacketEntry[] = []
  const seen = new Set<string>()

  for (const change of sheetDiff.changed) {
    const blast = blastRadiusOf(change.selector, { ...deps, view })
    const scope = scopeSignalOf({
      source: 'rule',
      matched_count: blast.matched_count,
      captured_count: blast.captures.length,
    })
    const signature = ruleSignature(change.key)
    seen.add(signature)
    const entry = addDevtoolsEntry(draft, {
      signature,
      selector: change.selector,
      sheet: change.sheet,
      diff: change.diff,
      blast: { ...blast, captures: blast.captures.map((result) => result.capture) },
      scope,
      steering: steerFor(session.styling_system, scope),
      supersedes: session.entries.get(signature),
    })
    session.entries.set(signature, entry.entry_id)
    entries.push(entry)
    changes.push(entry)
  }

  for (const change of inlineDiff.changed) {
    const captured = captureTarget(change.element, view)
    const selector = selectorPathOf(captured.capture)
    const scope = scopeSignalOf({ source: 'inline', matched_count: 1, captured_count: 1 })
    const signature = inlineSignature(selector)
    seen.add(signature)
    const entry = addDevtoolsEntry(draft, {
      signature,
      selector,
      diff: change.diff,
      blast: {
        matched_count: 1,
        captures: [captured.capture],
        truncated: false,
        dropped: 0,
        unqueryable: false,
      },
      scope,
      steering: steerFor(session.styling_system, scope),
      supersedes: session.entries.get(signature),
    })
    session.entries.set(signature, entry.entry_id)
    entries.push(entry)
    changes.push(entry)
  }

  // Everything that WAS a change and is not one any more. Without this, setting a value back
  // to where it started leaves the old entry live and the pull request changes it anyway.
  for (const [signature, entryId] of session.entries) {
    if (seen.has(signature)) continue
    const tombstone = addRevertedEntry(draft, {
      signature,
      selector: signature.split('||').slice(1).join('||'),
      supersedes: entryId,
      source: signature.startsWith('inline||') ? 'inline' : 'rule',
    })
    session.entries.set(signature, tombstone.entry_id)
    entries.push(tombstone)
  }

  // LANDED CAPTURES ONLY. This count travels to the panel as `state.captures`, where it feeds
  // the tooltip's "N captured so far" and the stopped line's split between "your captured
  // changes stay in the list" and "nothing was captured" — both sentences about rows. A sweep
  // that found nothing (a page script touching inline styles buys those for free) and a sweep
  // that only retired reverted entries put no rows in the list, so neither may count.
  if (changes.length > 0) session.captures++
  const pixels = witness(
    { geometry: session.baseline.geometry, pixels: session.baseline.pixels },
    { geometry: after.geometry, pixels: after.pixels },
  )
  const verdict = verdictFor({
    change_count: changes.length,
    readability: after.readability,
    witness: pixels,
  })
  // The caveats belong ON THE PACKET, not only in the toast. They are the list of things this
  // capture could NOT see — the non-enumerable inspector stylesheet, edits inside unreadable
  // sheets, and (with no bitmap permission) any repaint-only change. A reviewer reading the PR
  // cannot see the designer's screen, and the resolver cannot ask. Stamped on every entry this
  // run produced, because an entry that travels without them looks more complete than it is.
  // What is in the list depends on which instrument answered — see `captureVerdict.caveatsFor`.
  for (const entry of entries) {
    ;(entry.intent as Record<string, unknown>).caveats = verdict.caveats
  }
  return {
    verdict,
    entries,
    changes,
    readability: after.readability,
    witness: pixels,
    reformatted: inlineDiff.reformatted,
    ms: after.ms,
  }
}
