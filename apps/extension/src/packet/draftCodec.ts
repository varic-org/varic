import { createDraft, defaultClock } from './packetDraft'
import type { PacketDraft } from './packetDraft'
import type { AssetRef, BuildHint, Capability, PacketEntry, TargetPacket } from '../types/packet'
import type { Environment, PageContext, SitePointer } from '../types/packet'

/**
 * A draft, flattened so it can be handed to the service worker and back.
 *
 * WHY IT NEEDS A CODEC AT ALL. `PacketDraft` holds two `Map`s (`targets`, `fingerprints`)
 * and a `clock`. `JSON.stringify` turns a Map into `{}` — silently, with no error — so a
 * naive round trip would return a draft whose targets had all vanished while its entries
 * still referenced them by id. Every mark would survive as a row in the list and resolve to
 * nothing. That is the exact class of failure this file exists to prevent, which is why the
 * round trip is unit-tested rather than eyeballed.
 *
 * THE CLOCK IS DROPPED AND REMADE. It is a pair of functions; there is nothing to store.
 * Re-attaching the default is safe because `nextId` is `Date.now()`-based rather than a bare
 * counter, so ids minted after a reload cannot collide with ids minted before it unless the
 * reload lands inside the same millisecond AND the module counter realigns.
 */
export interface StoredDraft {
  readonly v: 1
  readonly build_id: string
  readonly idempotency_key: string
  readonly created_at: string
  readonly site: SitePointer
  readonly page: PageContext
  /** '' until Build was accepted. A spent draft that came back from storage without this
   *  would take new marks onto a build id the server already has. */
  readonly sent_at: string
  readonly environment: Environment
  readonly capabilities: Capability[]
  readonly build_hints: BuildHint[]
  readonly assets: AssetRef[]
  readonly targets: [string, TargetPacket][]
  readonly entries: PacketEntry[]
  readonly fingerprints: [string, string][]
}

export function serializeDraft(draft: PacketDraft): StoredDraft {
  return {
    v: 1,
    build_id: draft.build_id,
    idempotency_key: draft.idempotency_key,
    created_at: draft.created_at,
    site: draft.site,
    page: draft.page,
    sent_at: draft.sent_at,
    environment: draft.environment,
    capabilities: [...draft.capabilities],
    build_hints: [...draft.build_hints],
    assets: [...draft.assets],
    targets: [...draft.targets.entries()],
    entries: [...draft.entries],
    fingerprints: [...draft.fingerprints.entries()],
  }
}

/**
 * Rebuild a draft from storage, or `null` when the stored value is not one.
 *
 * RETURNS NULL RATHER THAN THROWING. This runs on content-script injection, before the
 * designer has done anything, and the stored value may be from an older build of the
 * extension. A throw there would leave the page with no draft AND no working capture; a
 * null simply starts a fresh one, which is what the designer would get anyway.
 */
export function reviveDraft(value: unknown): PacketDraft | null {
  if (typeof value !== 'object' || value === null) return null
  const raw = value as Partial<StoredDraft>
  if (raw.v !== 1) return null
  if (typeof raw.build_id !== 'string' || raw.build_id === '') return null
  if (!Array.isArray(raw.entries) || !Array.isArray(raw.targets)) return null
  // Built through createDraft so a field added to PacketDraft since this was stored gets
  // its real default instead of `undefined` — the stored half then overwrites what it knows.
  const base = createDraft({
    site: raw.site as SitePointer,
    page: raw.page as PageContext,
    environment: raw.environment as Environment,
    capabilities: raw.capabilities,
  })
  return {
    ...base,
    build_id: raw.build_id,
    idempotency_key: raw.idempotency_key ?? raw.build_id,
    created_at: raw.created_at ?? base.created_at,
    // `?? ''` rather than a version bump: a draft stored by a build of the extension that
    // predates the field is an UNSENT draft, which is exactly what '' means. Revving `v`
    // would have thrown that draft away — the designer's unsent marks — to record something
    // its default already says.
    sent_at: raw.sent_at ?? '',
    clock: defaultClock,
    build_hints: raw.build_hints ?? [],
    assets: raw.assets ?? [],
    entries: raw.entries as PacketEntry[],
    targets: new Map(raw.targets as [string, TargetPacket][]),
    fingerprints: new Map((raw.fingerprints ?? []) as [string, string][]),
  }
}
