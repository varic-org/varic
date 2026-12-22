// A workstream: one objective, built by chatting, on its own branch.
/** The commit Ship last sent from a workstream, when, and its pull request ('' = none). */
export interface StreamShipped { sha: string; at: string; pr_url: string }

/** A workstream's chat and where its work stands. */
export interface StreamBuild {
  agent_id: number
  session: number
  shipped: StreamShipped | null
  /** What Ship does: opens a pull request, or puts the work on the workstream's branch. */
  ships: 'pr' | 'branch'
  /** The revert or ship under way. */
  busy: 'revert' | 'ship' | null
  /** Why the last revert or ship failed. '' = it did not. */
  error: string
  /** Its chat right now: a reply is running, or one waits for the person's approval. */
  activity?: 'working' | 'waiting' | null
  /** Why the workspace's ticket rule holds it: nothing is sent or shipped. '' = it does not. */
  held?: string
  /** How its chat asks before a step. */
  approvals?: 'ask' | 'auto' | 'all'
}

export interface Stream {
  id: number
  name: string
  status: 'active' | 'closed'
  base_branch: string
  // FB-3: per-stream ship target. target_branch is resolved (falls back to default_branch);
  // is_branch_target is true when the target differs from the project default.
  target_branch: string
  default_branch: string
  is_branch_target: boolean
  // FB-27/FB-30: true when base_branch is a branch the USER owns — varic commits onto it and
  // delivers by pull request instead of fast-forwarding the target onto it.
  user_owned_branch?: boolean
  created_at: string
  /** Its implementing issue; null/absent = none, and then no issue UI anywhere. */
  issue?: StreamIssue | null
  /** Create/link responses only: the tracker failed, so the issue part did not happen. '' = fine. */
  notice?: string
  /** Its chat and where its work stands. */
  build: StreamBuild
}

/** The tracker in effect (chosen, or detected from the workspace's connections), as the
 *  New-workstream dialog sees it. */
export interface IssueTrackerOffer {
  name: string
  /** One of its tickets in a sentence: "Jira ticket". */
  noun: string
  can_create: boolean
  /** Where new tickets go ('' = Varic could not tell; `ask` says what to ask). */
  scope: string
  /** How a person reads `scope`: `KAN`, or `KAN · acme` with several sites. */
  scope_label: string
  /** Varic picked it from the connections, not an admin. */
  detected: boolean
}

/** A place a tracker's new tickets may go. */
export interface IssueTrackerScope {
  value: string
  label: string
  name: string
}

/** A tracker the dialog asks about, with its places (null = type one). */
export interface IssueTrackerAskOption {
  id: string
  name: string
  noun: string
  /** What its place is called: "Jira project key", "Linear team". */
  scope_label: string
  scopes: IssueTrackerScope[] | null
}

/** The New-workstream dialog's question: the tracker it may offer "create one" in, what to
 *  ask once when Varic can't tell, and whether the workspace requires a ticket key. */
export interface IssueTrackerAnswer {
  tracker: IssueTrackerOffer | null
  ask?: { trackers: IssueTrackerAskOption[] } | null
  required?: boolean
}

export interface StreamIssue {
  key: string
  /** '' = the key is plain text (the workspace has no issue link pattern). */
  url: string
  title: string
  /** false = linked after the branch was named: the key reaches the PR title only. */
  in_branch: boolean
  /** The tracker the key was checked or created in (`jira`, `linear`, `github_issues`); '' = none. */
  tracker?: string
}

// FB-3: the repo's branches for the stream target-branch picker (default first).
export interface BranchesOut {
  default_branch: string
  branches: string[]
}
