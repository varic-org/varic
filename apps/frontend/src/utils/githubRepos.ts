// One granted repository → one picker row. A pure leaf, with one type-only import.
//
// It is separate from the component for the reason every leaf in this tree is: what a row
// SAYS is invisible when it is wrong. A repo whose label is not its `full_name` still
// renders — and quietly stops being findable, because the combobox filters on the label
// (`SearchSelect` → `useListCollection({ itemToString: i => i.label })`). Nothing fails; the
// user simply types `storefront` and is told no repositories match.
//
// Run: npm test -w apps/frontend  (test/github_repos.test.mjs)
import type { GitHubRepo } from '../services/githubTypes'

export interface RepoOption {
  /** What `link-repo` is sent, and what `Project.github_repo` stores. */
  value: string
  /** THE FILTERED STRING. `owner/name`, so typing either half finds the repo. */
  label: string
  /** Renders the `Private` badge. Kept as data, not as a node, so the mapping is testable
   *  without a renderer. */
  private: boolean
}

/**
 * Every granted repo, in the order the grant served them.
 *
 * NOT SORTED, and that is deliberate: GitHub's installation listing is already ordered
 * (most recently pushed first for the common case), and re-sorting alphabetically would
 * bury the repo somebody just created under a hundred old ones.
 *
 * ONE LINE PER ROW. The repo's `description` used to be a second line here and was dropped
 * once the real picker made the cost obvious: the name is enough. A row is scanned for a
 * name; a paragraph under each of a hundred of them is what makes the scan slow.
 */
export function repoOptions(repos: readonly GitHubRepo[]): RepoOption[] {
  return repos.map(r => ({
    value: r.full_name,
    label: r.full_name,
    private: Boolean(r.private),
  }))
}
