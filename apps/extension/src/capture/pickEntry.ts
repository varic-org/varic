import { attachAsset } from './cropAsset'
import { addEntry, internTarget } from '../packet/packetDraft'
import type { DuplicateScanResult } from './duplicateScan'
import type { ImageEvidence } from './bitmapSource'
import type { PacketDraft } from '../packet/packetDraft'
import type { PacketEntry } from '../types/packet'
import type { CaptureCaps } from './targetCapture'
import type { TargetCapture } from '../types/target'

/**
 * A completed pick becomes ONE entry on the draft.
 *
 * `mode` is `'pick'` and stays `'pick'`: the wire vocabulary is asserted equal to the
 * backend's KNOWN_MODES by `manifestPolicy.test.ts`, and the two drifted once already —
 * silently, because open payloads never 400.
 *
 * The intent blob is open by design (a new capture mode must not be a Chrome Web Store
 * release), so the caps live here rather than on the closed target schema. That is the
 * honest place for them: a truncation is a fact about THIS capture, not about the element.
 */

export type PickScope = 'one' | 'all'

export interface ScopeAnswer {
  scope: PickScope
  /** How many elements `all` would touch. 1 when the question was never asked. */
  count: number
  index: number
  /** False when the question was not asked — never conflate "said one" with "never asked". */
  asked: boolean
}

export interface TextChange {
  kind: 'text'
  from: string
  to: string
}

/** One property inside a style change. Several make up a mark that touched several. */
export interface StyleDeclaration {
  property: string
  /** 'all' or one box side. Absent for properties that have no sides. */
  side?: string
  from: string
  to: string
  /** Signed, in the property's own unit — the delta the designer actually expressed. */
  delta: number
  /** Typed in by hand rather than stepped off the element's own computed value. */
  manual?: boolean
}

export interface StyleChange {
  kind: 'style'
  /**
   * The FIRST changed property, kept flat for every reader that predates `declarations`.
   * Removing these to make room for the list would blank the summary line on marks that
   * used to have one.
   */
  property: string
  side?: string
  from: string
  to: string
  delta: number
  /**
   * EVERY property this mark changes, in the order they were touched.
   *
   * The same key a DevTools capture uses, so `extension_marks.change_lines` renders all of
   * them into the ticket and the PR body with no server change.
   */
  declarations?: StyleDeclaration[]
}

export type PickChange = TextChange | StyleChange

export interface PickSubmission {
  capture: TargetCapture
  change: PickChange
  scope: ScopeAnswer
  caps: CaptureCaps
  /**
   * The pick-time crop — element box plus context, ring composited in the encoder (§6.2).
   * ABSENT when the designer submitted before the async crop landed, or when the crop was
   * superseded by a re-pick: the mark never waits on a picture and never carries the wrong
   * one. An `ImageEvidence` with `available: false` is a crop that was ATTEMPTED and failed,
   * which is a different fact and stated as such.
   */
  image?: ImageEvidence
  /** The page-wide duplicate scan (§6.3). `{count: 0}` is a real answer, not an absence. */
  duplicates?: DuplicateScanResult
  note?: string
  /** Set when the designer edited an existing mark rather than making a new one. */
  supersedes?: string
}

export function isNoOp(change: PickChange): boolean {
  if (change.kind === 'text') return change.to.trim() === '' || change.to === change.from
  return change.delta === 0 || change.from === change.to
}

/**
 * Interns the element (dedup by stable selector, so an element picked twice is ONE target)
 * and appends the entry. Returns the entry so a caller can hold its id for a later edit.
 */
export function addPickEntry(draft: PacketDraft, submission: PickSubmission): PacketEntry {
  const image = submission.image
  // The crop's AssetRef joins the packet HERE, at entry-build time — the same moment the
  // area modes attach theirs — and the target itself gets its (previously dormant)
  // `crop_asset_id`, so the asset is reachable from the element as well as the entry.
  if (image !== undefined) attachAsset(draft, image)
  const capture =
    image?.available === true && image.asset_id !== undefined
      ? { ...submission.capture, crop_asset_id: image.asset_id }
      : submission.capture
  const targetId = internTarget(draft, capture)
  const entry = addEntry(draft, {
    mode: 'pick',
    targets: [targetId],
    note: submission.note,
    supersedes: submission.supersedes,
    intent: {
      ...submission.change,
      units: 'css-px',
      scope: {
        applies_to: submission.scope.scope,
        sibling_count: submission.scope.count,
        sibling_index: submission.scope.index,
        // The distinction the resolver cannot recover: an unasked question and a question
        // answered "just this one" produce the same scope and mean different things.
        asked_at_pick_time: submission.scope.asked,
      },
      // The evidence states its own delivery status, exactly as a region's does — a reader
      // downstream must be able to tell "arrived" from "referenced and never uploaded".
      ...(image === undefined ? {} : { image }),
      ...(submission.duplicates === undefined ? {} : { duplicates: submission.duplicates }),
      caps: {
        ...submission.caps,
        // Honesty about the picture, in the same place every other cap lives: false covers
        // both "the crop had not landed when the designer submitted" and "it failed" —
        // `intent.image.reason` distinguishes the two when there is one.
        image_available: image?.available === true,
      },
    },
  })
  return entry
}
