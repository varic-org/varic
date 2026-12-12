/**
 * Whether the build in front of the designer is the current one — decided here, in a pure
 * module, for the same reason as siteNotice.ts: `vitest.config.ts` runs in `node`, so the
 * panel itself is reachable from no test at all. Anything that decides what a designer READS
 * has to live out here or it is checked by nobody.
 *
 * WHY THIS EXISTS AT ALL. A server's test build is installed with Load unpacked, and an
 * unpacked extension NEVER auto-updates (the Chrome Web Store version does, so the panel
 * skips this check for it: panelView.ts, `update_url`). Nothing anywhere told a
 * designer their build had been superseded: they kept running it, indefinitely, against a
 * server that had moved on. The failure is silent in both directions, which is what makes it
 * expensive — a bug report against a months-old build looks like a live defect, and the
 * "fix" is a visit to that person's laptop, which does not scale past the first one.
 *
 * The publisher already writes `extension-<lane>.json` beside the zip on every release
 * (infra/scripts/release-extension.sh). This reads it. No new server surface.
 */

/** What `extension-<lane>.json` carries. Only `version` is load-bearing here. */
export interface PublishedBuild {
  version?: unknown
  lane?: unknown
  file?: unknown
}

export type UpdateState =
  /** Running the newest published build — say nothing at all. */
  | { kind: 'current' }
  /**
   * The check could not be made: offline, the lane has no published manifest (`local`), a
   * 404, malformed JSON. NEVER shown. A network blip must not be able to tell a designer
   * their build is stale — a false "you are out of date" burns the credibility of the true
   * one, and this notice only works if it is believed.
   */
  | { kind: 'unknown' }
  | { kind: 'stale'; running: string; available: string }

/** `"0.2.0"` -> `[0, 2, 0]`; null when it is not a plain dotted-numeric version. */
function parts(v: string): number[] | null {
  if (typeof v !== 'string' || v.trim() === '') return null
  const out: number[] = []
  for (const piece of v.trim().split('.')) {
    if (!/^\d+$/.test(piece)) return null
    out.push(Number(piece))
  }
  return out.length > 0 ? out : null
}

/**
 * Is `published` strictly newer than `running`?
 *
 * STRICTLY, not merely different. A developer on a locally-built version ahead of the
 * published one must never be told to "update" to something older — that would send them
 * backwards, and it is the state every person working on the extension is in.
 */
export function isNewer(published: string, running: string): boolean {
  const a = parts(published)
  const b = parts(running)
  if (!a || !b) return false
  const len = Math.max(a.length, b.length)
  for (let i = 0; i < len; i++) {
    const x = a[i] ?? 0
    const y = b[i] ?? 0
    if (x !== y) return x > y
  }
  return false
}

/** Decide from the running build and whatever the manifest fetch produced. */
export function updateState(running: string, published: PublishedBuild | null): UpdateState {
  if (!published || typeof published.version !== 'string') return { kind: 'unknown' }
  const available = published.version
  if (!parts(available) || !parts(running)) return { kind: 'unknown' }
  return isNewer(available, running)
    ? { kind: 'stale', running, available }
    : { kind: 'current' }
}

/**
 * The chip's text and hover, or null when there is nothing to say.
 *
 * Deliberately short: it sits beside the product name in a 352px header, and the version
 * chip it replaces is already the narrowest thing there. The full sentence is the `title`,
 * because the one thing a designer needs on hover is what to DO — an unpacked extension does
 * not update itself, so "download it again" is the whole instruction.
 */
export function updateChip(state: UpdateState): { text: string; title: string } | null {
  if (state.kind !== 'stale') return null
  return {
    text: `v${state.running} · update`,
    title:
      `You are running v${state.running}. v${state.available} has been published. ` +
      `An unpacked extension never updates itself — download it again and press Reload ` +
      `on chrome://extensions.`,
  }
}
