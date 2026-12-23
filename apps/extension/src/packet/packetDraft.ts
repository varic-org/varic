import { CLIENT_VERSION } from '../clientVersion'
import { ENVELOPE_VERSION } from '../types/packet'
import type {
  AssetRef,
  BuildHint,
  Capability,
  CaptureMode,
  EntryIntent,
  Environment,
  EvidencePacket,
  PacketEntry,
  PageContext,
  SitePointer,
} from '../types/packet'
import type { TargetCapture, TargetPacket } from '../types/target'

/**
 * The seams the builder needs from the outside world. Injected so tests get deterministic
 * ids and timestamps without stubbing globals.
 */
export interface DraftClock {
  now(): string
  nextId(prefix: string): string
}

let counter = 0

export const defaultClock: DraftClock = {
  now: () => new Date().toISOString(),
  nextId: (prefix) => `${prefix}_${Date.now().toString(36)}${(counter++).toString(36)}`,
}

export interface DraftInit {
  site: SitePointer
  page: PageContext
  environment: Environment
  capabilities?: Capability[]
  clock?: DraftClock
}

/**
 * A packet under construction. Created when the designer starts marking up a page and
 * finalised when Build is pressed.
 *
 * `build_id` and `idempotency_key` are minted ONCE, here, and never touched again — a
 * transport that regenerated the key per HTTP attempt would defeat deduplication exactly
 * when it matters, on the retry.
 */
export interface PacketDraft {
  readonly build_id: string
  readonly idempotency_key: string
  readonly created_at: string
  readonly clock: DraftClock
  readonly site: SitePointer
  /** Where the session BEGAN. The envelope's page, and a fallback — never the answer to
   * "where was this mark made", which is `currentPage` at the moment it was made. */
  readonly page: PageContext
  /**
   * Where the NEXT mark will be stamped as having been made.
   *
   * MUTABLE, and the only mutable field on the draft. A build covers one origin but may
   * cover several pages of it, and the content script is the only thing that can know
   * which page it is on right now — `packetDraft` has no DOM by design. So the content
   * script refreshes this immediately before recording a mark, which is what makes a
   * single-page app's `pushState` route change work: nothing here waits for a page load,
   * because in a SPA there isn't one.
   */
  currentPage: PageContext
  /**
   * When this draft was SENT, ISO — '' while it is still being marked up.
   *
   * MUTABLE, and the second field that is, for a reason the panel's session list made
   * unavoidable: `build_id` and `idempotency_key` are minted once here, so every submit of
   * one draft is THE SAME BUILD by construction. That is the property the dedup contract
   * wants, and it means a draft that has been sent is spent — marks added to it afterwards
   * would ride a packet the server already has and be silently swallowed. Stamping the
   * moment it was sent is what lets `markingOn()` open a fresh draft for the next mark
   * instead, and what lets the panel draw a sent session as sent.
   */
  sent_at: string
  readonly environment: Environment
  readonly capabilities: Capability[]
  readonly build_hints: BuildHint[]
  readonly assets: AssetRef[]
  readonly targets: Map<string, TargetPacket>
  readonly entries: PacketEntry[]
  /** fingerprint -> target_id. The dedup index behind `internTarget`. */
  readonly fingerprints: Map<string, string>
}

/**
 * All capture modes this build can actually produce.
 *
 * `devtools_diff` joined the list when `src/devtools/` landed and the install could actually
 * produce one. It is a narrower claim than it looks: it says this build can diff two states of
 * the enumerable CSSOM, not that it can see every edit a designer makes. What it cannot see is
 * on the entry itself (`captureVerdict.caveats`), because that is a per-capture fact.
 *
 * `crops` joined on 2026-08-22, with `activeTab` and the pixel path. It is the same narrow
 * claim as the others: this install can TAKE a crop of a region. It says nothing about whether
 * the bytes have reached storage — that is per-asset and lives on `ImageEvidence.delivery`.
 *
 * `answer_questions` is STILL DELIBERATELY ABSENT, and the reason is worth reading before
 * anybody adds it. The backend uses this flag to decide whether a question is deliverable to
 * this install; declaring it would make a build park, waiting on an answer, behind a UI that
 * does not exist. What has to exist first: a surface in the panel that renders a pending
 * question, a message on the content↔worker protocol that carries the answer back, and a poll
 * or push that notices a question arrived after the build was submitted. None of the three is
 * built. Declaring none is a slower product; declaring one we cannot honour is a stuck one.
 */
export const CAPABILITIES: Capability[] = ['crops', 'devtools_diff', 'recapture', 'region']

export function createDraft(init: DraftInit): PacketDraft {
  const clock = init.clock ?? defaultClock
  const buildId = clock.nextId('bld')
  return {
    build_id: buildId,
    idempotency_key: buildId,
    created_at: clock.now(),
    clock,
    site: init.site,
    page: init.page,
    currentPage: init.page,
    sent_at: '',
    environment: init.environment,
    capabilities: init.capabilities ?? CAPABILITIES,
    build_hints: [],
    assets: [],
    targets: new Map(),
    entries: [],
    fingerprints: new Map(),
  }
}

/**
 * A SENT DRAFT IS SPENT. `build_id` and `idempotency_key` are minted once per draft, so a
 * mark added after Build would ride a packet the server already has: the submit dedups on the
 * key, returns the ORIGINAL build, and the mark is silently swallowed — nothing anywhere
 * would say so (EXTENSION_SESSIONS_PLAN §7).
 *
 * ONE FUNCTION, TWO CALLERS, ON PURPOSE: the next mark's funnel (`markingOn`) and the panel's
 * "Mark up this page" renew both ask this before deciding whether to open a fresh draft. Two
 * spellings of "is this draft still writable" is how the two paths drift apart and one of
 * them starts feeding a spent idempotency key.
 */
export function isSpent(draft: { sent_at: string } | null): boolean {
  return draft !== null && draft.sent_at !== ''
}

/**
 * The identity an element is deduplicated by. `css_stable` first because it is the only one
 * meaningful across builds; `css` then `xpath` as fallbacks. An element with none of the
 * three cannot be deduplicated and gets a fresh id every time — correct, if wasteful.
 */
export function fingerprint(capture: TargetCapture): string | null {
  const s = capture.selectors
  // `|| null`, not `?? null`: an EMPTY selector is not a selector. The schema's own rule is
  // that an unbuildable selector is absent rather than '' — a '' fingerprint would collapse
  // every unidentifiable element on the page into one target.
  const css = s.css_stable || s.css
  // Siblings of one component share a selector; the xpath is what tells them apart.
  if (css && s.xpath) return `${css} @ ${s.xpath}`
  return css || s.xpath || null
}

/**
 * Put an element in the packet's target map and return its id.
 *
 * Called again for the SAME element — hand-picked once, then hit by a DevTools diff — it
 * returns the id already assigned and merges only the fields the first capture lacked.
 * Existing values always win: the first capture saw the element in the state the designer
 * was actually looking at.
 */
export function internTarget(draft: PacketDraft, capture: TargetCapture): string {
  const fp = fingerprint(capture)
  const existingId = fp === null ? undefined : draft.fingerprints.get(fp)
  if (existingId !== undefined) {
    const existing = draft.targets.get(existingId)
    if (existing) mergeInto(existing, capture)
    return existingId
  }
  const id = draft.clock.nextId('t')
  draft.targets.set(id, { ...capture, target_id: id })
  if (fp !== null) draft.fingerprints.set(fp, id)
  return id
}

function mergeInto(existing: TargetPacket, capture: TargetCapture): void {
  if (!existing.selectors.css_stable && capture.selectors.css_stable) {
    existing.selectors.css_stable = capture.selectors.css_stable
  }
  if (!existing.selectors.xpath && capture.selectors.xpath) {
    existing.selectors.xpath = capture.selectors.xpath
  }
  if (!existing.identity.framework && capture.identity.framework) {
    existing.identity.framework = capture.identity.framework
  }
  if (!existing.crop_asset_id && capture.crop_asset_id) {
    existing.crop_asset_id = capture.crop_asset_id
  }
  if (existing.matched_rules.length === 0 && capture.matched_rules.length > 0) {
    existing.matched_rules = capture.matched_rules
  }
}

export interface EntryInit {
  mode: CaptureMode
  intent: EntryIntent
  targets: string[]
  note?: string
  /** The entry this one replaces. See PacketEntry.supersedes — the packet is a state. */
  supersedes?: string
}

export function addEntry(draft: PacketDraft, init: EntryInit): PacketEntry {
  const entry: PacketEntry = {
    entry_id: draft.clock.nextId('e'),
    mode: init.mode,
    created_at: draft.clock.now(),
    note: init.note ?? '',
    targets: init.targets,
    intent: init.intent,
    // COPIED, not referenced: `currentPage` is mutated in place as the designer moves, and
    // a shared reference would silently rewrite the page of every mark already recorded.
    page: { ...draft.currentPage },
  }
  if (init.supersedes !== undefined) entry.supersedes = init.supersedes
  draft.entries.push(entry)
  return entry
}

/**
 * The entries that make up the CURRENT state — every entry no later entry supersedes.
 * Superseded entries stay in the packet as provenance; they are just not the state.
 * Chains collapse: e1 <- e2 <- e3 leaves only e3.
 */
export function activeEntries(packet: EvidencePacket): PacketEntry[] {
  return liveEntries(packet.entries)
}

/**
 * The same rule over a draft's entries, before it is frozen into a packet. The side panel's
 * list has to answer "what is in the packet right now" while the designer is still marking
 * up, and re-deriving the supersede rule there would be a second copy of it.
 */
export function liveEntries(entries: PacketEntry[]): PacketEntry[] {
  const replaced = new Set<string>()
  for (const e of entries) {
    if (e.supersedes !== undefined) replaced.add(e.supersedes)
  }
  return entries.filter((e) => !replaced.has(e.entry_id))
}

/**
 * Freeze the draft into the wire packet. Pure: calling it twice yields the same
 * `build_id` / `idempotency_key`, which is what makes a retry a retry.
 */
export function toPacket(draft: PacketDraft): EvidencePacket {
  const live = liveEntries(draft.entries)
  const liveIds = new Set(live.map((e) => e.entry_id))
  return {
    v: 1,
    schema: { envelope: ENVELOPE_VERSION, client: CLIENT_VERSION },
    capabilities: draft.capabilities,
    build_id: draft.build_id,
    created_at: draft.created_at,
    idempotency_key: draft.idempotency_key,
    site: draft.site,
    page: draft.page,
    environment: draft.environment,
    build_hints: draft.build_hints,
    assets: draft.assets,
    targets: Object.fromEntries(draft.targets),
    entries: live.map((e) => ({ ...e })),
    // PROVENANCE, kept OUT of `entries` (envelope 2). It used to sit inline and every
    // reader had to exclude it — seven of them, and the ingest's own docstring named the
    // hazard: "an end that missed it would silently re-create the collapse". Separating
    // the arrays makes `entries` the live set BY CONSTRUCTION, so a reader that forgets is
    // still correct. Dropping these client-side instead would be cheaper and worse: a
    // buggy client could silently discard a LIVE mark with nothing able to detect it, and
    // "why did they re-capture?" is a real signal about the product.
    superseded: draft.entries.filter((e) => !liveIds.has(e.entry_id)).map((e) => ({ ...e })),
  }
}

/**
 * Drop one entry from the draft, by id. Returns whether anything was dropped.
 *
 * The panel's `.del` button. This is a REMOVAL, not a supersede: `supersedes` records that a
 * mark was replaced by a better one and is provenance the resolver reads. A mark the designer
 * deleted before ever pressing Build was never evidence of anything, and shipping it inside
 * the packet as history would mean the PR gets a suggestion the designer explicitly withdrew.
 */
export function removeEntry(draft: PacketDraft, entryId: string): boolean {
  const at = draft.entries.findIndex((e) => e.entry_id === entryId)
  if (at === -1) return false
  draft.entries.splice(at, 1)
  return true
}

/**
 * The panel's "Clear all changes".
 *
 * ASSETS GO WITH THE ENTRIES. `toPacket` ships `draft.assets` verbatim, not the subset the
 * entries reach, so a leftover `AssetRef` is still DECLARED on the build: `deliverCrops`
 * uploads its pixels and it spends one of the 24 images a build is allowed, for a mark the
 * designer explicitly withdrew. Each crop mints a fresh id, so nothing is reused by keeping
 * one — the comment that used to sit here said a cleared draft "submits nothing regardless",
 * which was true of entries and false of everything else in the packet.
 *
 * TARGETS STAY, and that is a different call: they are interned by fingerprint, so marking
 * the same element again reuses the id instead of minting a second one for the same thing.
 */
export function clearEntries(draft: PacketDraft): void {
  draft.entries.length = 0
  draft.assets.length = 0
}
