// What the room shows about a workstream's issue, decided PURE (no react) so
// `test/issue_state.test.mjs` can run it under node's built-in runner. No issue, no UI.

import type { StreamIssue } from '../../../services/devtoolsService'

export const LINKED_LATER = 'Branch already named — key will be in the PR title.'

export interface IssueView {
  key: string
  /** '' = plain text: the workspace has no link pattern. */
  href: string
  /** The tracker's title for it; '' = none was read (no tracker, or it has not answered). */
  title: string
  label: string
  /** The strip under the bar, or null when the key is already in the branch. */
  note: string | null
  /** The tracker's logo (a `VendorMark` id), or '' when no tracker answered for the key. */
  mark: string
}

/** A tracker's logo: Jira's is the Atlassian source's mark, GitHub Issues' is GitHub's. */
const TRACKER_MARK: Record<string, string> = { jira: 'atlassian', linear: 'linear', github_issues: 'github' }

export function issueView(issue: StreamIssue | null | undefined): IssueView | null {
  if (!issue || !issue.key) return null
  return {
    key: issue.key,
    href: issue.url,
    title: issue.title,
    label: issue.title ? `Ticket ${issue.key}: ${issue.title}` : `Ticket ${issue.key}`,
    note: issue.in_branch ? null : `Linked ${issue.key}. ${LINKED_LATER}`,
    mark: TRACKER_MARK[issue.tracker ?? ''] ?? '',
  }
}
