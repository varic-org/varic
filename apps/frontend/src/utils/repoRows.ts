// What one repository row says in a picker. Pure, so it is node-tested.
import type { CodeHostRepo } from '../services/codeHostTypes'

export interface RepoRow {
  value: string
  /** The repository's full name; the search matches it. */
  label: string
  note: string
}

/** Rows matching `query` (either half of `owner/name`), in the order the host served them:
 *  most recently pushed first. `self` is the project picking, never named as a user. */
export function repoRows(repos: readonly CodeHostRepo[], query: string, self = ''): RepoRow[] {
  const q = query.trim().toLowerCase()
  return repos
    .filter(r => !q || r.full_name.toLowerCase().includes(q))
    .map(r => {
      const users = r.used_by.filter(p => p !== self)
      return { value: r.full_name, label: r.full_name, note: users.length ? `Used by ${users.join(', ')}` : r.private ? 'Private' : '' }
    })
}
