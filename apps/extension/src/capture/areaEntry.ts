import { attachAsset } from './cropAsset'
import { addEntry, internTarget } from '../packet/packetDraft'
import type { CaptureMode, PacketEntry } from '../types/packet'
import type { Disposition } from './markIntent'
import type { ImageEvidence } from './bitmapSource'
import type { MeasureMark } from './measureMarks'
import type { PacketDraft } from '../packet/packetDraft'
import type { RankedTargetEntry } from './regionScan'
import type { Rect, ScrollOffset, TargetCapture } from '../types/target'
import type { StyleChange } from './pickEntry'

/**
 * The two area modes become entries here, through the SAME path a pick takes:
 * `internTarget` + `addEntry`. There is deliberately no second packet builder — an element
 * measured and then picked is one target with two entries, and that only holds if both go
 * through the same intern.
 *
 * `mode` is `'measure'` / `'region'`, and those strings are the wire vocabulary asserted equal
 * to the backend's KNOWN_MODES by `manifestPolicy.test.ts`. They drifted once already,
 * silently, because open payloads never 400. `'draw'` is still in that vocabulary and no
 * longer built here: the mode was removed on 2026-10-13, and older builds' entries are read.
 */

export interface AreaEnv {
  dpr: number
  zoom: number
  scroll: ScrollOffset
}

/**
 * Every cap this entry hit, as a count. On `intent.caps` because the closed target schema has
 * nowhere to put a count (§0.1 item 5) and a truncation is a fact about THIS capture rather
 * than about the element.
 */
export interface AreaCaps {
  [key: string]: number | boolean
}

interface AreaInit {
  mode: CaptureMode
  kind: string
  /** The crop, when this mode takes one. Its AssetRef joins the packet here. */
  image?: ImageEvidence
  intent: Record<string, unknown>
  targets: TargetCapture[]
  disposition: Disposition
  note?: string
  env: AreaEnv
  caps: AreaCaps
}

function addAreaEntry(draft: PacketDraft, init: AreaInit): PacketEntry {
  if (init.image !== undefined) attachAsset(draft, init.image)
  return addEntry(draft, {
    mode: init.mode,
    targets: init.targets.map((capture) => internTarget(draft, capture)),
    note: init.note,
    intent: {
      kind: init.kind,
      ...init.intent,
      disposition: init.disposition,
      // OQ-4: the CHOICE of unit stays open, the LABELING never was optional. dpr and zoom
      // ride along on the ENTRY as well as the envelope because both can change mid-session
      // (a designer zooms, then measures) and the envelope records only the last state.
      units: 'css-px',
      dpr: init.env.dpr,
      zoom: init.env.zoom,
      scroll: init.env.scroll,
      caps: init.caps,
    },
  })
}

export interface MeasureSubmission {
  marks: MeasureMark[]
  targets: TargetCapture[]
  disposition: Disposition
  /** The SHOULD BE stepper's output. Absent when the designer stated no target value. */
  change?: StyleChange
  note?: string
  env: AreaEnv
  caps: AreaCaps
}

export function addMeasureEntry(draft: PacketDraft, sub: MeasureSubmission): PacketEntry {
  return addAreaEntry(draft, {
    mode: 'measure',
    kind: 'measure',
    intent: { marks: sub.marks, ...(sub.change === undefined ? {} : { should_be: sub.change }) },
    targets: sub.targets,
    disposition: sub.disposition,
    note: sub.note,
    env: sub.env,
    caps: sub.caps,
  })
}

export interface RegionSubmission {
  rect: Rect
  targets: TargetCapture[]
  /** How many elements the rectangle crossed, BEFORE the cap. */
  elementsFound: number
  /**
   * Per-element coverage, in LOCKSTEP with `targets` (best fit first). This is what lets
   * the objective tell the element the box WRAPS from the container that merely holds the
   * box — the distinction whose absence once repainted a page over a note about a button.
   */
  elementsRanked: RankedTargetEntry[]
  /** The crop of the rectangle. States its own absence with a reason when none was taken. */
  image: ImageEvidence
  disposition: Disposition
  note?: string
  env: AreaEnv
  caps: AreaCaps
}

/**
 * A region entry always states whether it has a picture — and, when it has one, whether that
 * picture has actually been uploaded yet (`ImageEvidence.delivery`). An empty `asset_id` that
 * reads like a capture which failed, and an `asset_id` that resolves to nothing, are the same
 * mistake made at two different stages; the evidence shape refuses both.
 */
export function addRegionEntry(draft: PacketDraft, sub: RegionSubmission): PacketEntry {
  return addAreaEntry(draft, {
    mode: 'region',
    kind: 'region',
    image: sub.image,
    intent: {
      rect: sub.rect,
      image: sub.image,
      elements_found: sub.elementsFound,
      elements_captured: sub.targets.length,
      elements_ranked: sub.elementsRanked,
    },
    targets: sub.targets,
    disposition: sub.disposition,
    note: sub.note,
    env: sub.env,
    caps: sub.caps,
  })
}
