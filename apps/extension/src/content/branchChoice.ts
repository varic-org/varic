import type { BranchSource, SitePointer } from '../types/packet'

/**
 * WHICH BRANCH THIS BUILD IS RESOLVED AGAINST, as the packet has to spell it.
 *
 * The pairing is the whole contract. `extension_resolve.branch_for` reads `site.branch` ONLY
 * when `site.branch_source` is one of `CHOSEN_BRANCH_SOURCES`; anything else falls through to
 * the project default. So there are exactly two honest shapes — a name with a source that says
 * a human picked it, or no name at all — and this module is the only place either is built.
 *
 * IT USED TO BE A LITERAL INLINE IN contentScript.ts, and that is how the wrong shape shipped:
 * `branch: 'main'` with `branch_source: 'default'`, sent by a client that had no picker at all.
 * The backend ranked the name above the project default and read it as the designer's answer,
 * so a project defaulting to `develop` had its marks resolved against a second clone of `main`
 * — a different tree, confident edits to code nobody was looking at, or an outright clone
 * failure where no `main` exists. It lives out here now because contentScript.ts registers
 * chrome and window listeners at module scope and therefore cannot be imported by a test: the
 * old guard was a regular expression over that file's own source text.
 */

/**
 * The source the backend reads as A HUMAN CHOSE THIS. Not invented here — it is a member of
 * `extension_resolve.CHOSEN_BRANCH_SOURCES`, and the only one this extension ever sends.
 */
const CHOSEN: BranchSource = 'user_selected'

/**
 * Both spellings the backend accepts, for READING a stored draft back.
 *
 * `remembered_per_domain` is never written here — the design is per-build, so nothing is
 * remembered. It is accepted on the way in so that a draft written by a later extension that
 * DOES remember is not silently downgraded to the default by this one.
 */
const HUMAN_CHOSE: string[] = [CHOSEN, 'remembered_per_domain']

/**
 * `ExtensionBuild.searched_branch` is `CharField(200)` and this value lands in it directly, so
 * a longer string is a `DataError` raised in `resolve_step`'s pre-loop — outside the per-route
 * guard, which leaves the build claimed RUNNING with no failure reason and no way back. git's
 * own ref limit is far below this, so nothing anybody actually has is being truncated.
 */
const MAX_BRANCH_CHARS = 200

/**
 * What the panel is allowed to have sent. The message hop is JSON and the panel is a
 * separately loaded bundle, so neither the type nor the length is anybody's promise here.
 */
export function normaliseBranch(value: unknown): string {
  if (typeof value !== 'string') return ''
  return value.trim().slice(0, MAX_BRANCH_CHARS)
}

/**
 * The site half of the envelope for a draft opened right now.
 *
 * `chosen === ''` is the ordinary case and the only one that may say `default`: it means
 * nobody has answered the question, and the backend supplies the project's own default branch.
 */
export function sitePointer(origin: string, chosen: string): SitePointer {
  const branch = normaliseBranch(chosen)
  return branch === ''
    ? { origin, branch: '', branch_source: 'default' }
    : { origin, branch, branch_source: CHOSEN }
}

/**
 * The choice carried by a draft that came back out of the worker, or '' when it carried none.
 *
 * `Partial`, because `reviveDraft` casts whatever was in storage straight to a `SitePointer`
 * and a draft written by an older build of the extension genuinely has no branch on it. The
 * runtime guards below still assume nothing: this is JSON off disk.
 */
export function chosenIn(site: Partial<SitePointer> | null | undefined): string {
  if (site === null || site === undefined) return ''
  return HUMAN_CHOSE.includes(String(site.branch_source ?? '')) ? normaliseBranch(site.branch) : ''
}
