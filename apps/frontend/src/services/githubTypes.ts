// "Connect GitHub" wire shapes — beside their service, not in `src/types/`, because they
// cross no feature boundary: two surfaces call one service and `src/types/` would invert
// the import direction (the recorded anti-pattern).
//
// Mirrors `agentbuilder/api_workflow_schemas.py` — `GitHubReposOut`, `GitHubRepoRow`,
// `GitHubLinkIn`, `GitHubLinkOut`.

/**
 * WHY the repo list looks the way it does, served rather than guessed.
 *
 * An empty `repos` means four different things and a bare `[]` renders the worst of them
 * ("you granted no repositories") for all four. Every value here is a state a surface has
 * to be able to say out loud:
 *
 * - `unset` — this account has never connected.
 * - `pending` — an org install a non-admin requested. NO installation, NO token, and it may
 *   never arrive. It must never render as connected (plan §8 R-1).
 * - `connected` — a live grant.
 * - `revoked` — the grant is gone on GitHub's side; the stored token is dead.
 * - `incomplete` — we hold a working token but no installation id, so pushes work and the
 *   repo list cannot be read. Not a failure, and not something to alarm about.
 */
export type GitHubGrant = 'unset' | 'pending' | 'connected' | 'revoked' | 'incomplete'

/**
 * WHICH grant a call is about. Every GitHub call now carries one, because a user may hold
 * SEVERAL (D2, 2026-09-09 — *"what if user want to connect other github account"*) and no
 * route may pick for them.
 *
 * - `projectId` — the grant that project is spending, resolved server-side from the project's
 *   OWN connection row. A project that was given none reads `unset`, however many its owner
 *   holds: that is the fix, a new project used to render "Connected — @you" before it existed.
 * - `connectId` — the grant a consent screen THIS surface opened produced. The create
 *   wizard's only handle, because it has no project until Create.
 *
 * Neither is `unset`. There is deliberately no "the user's account" case to fall back to.
 */
export interface GitHubScope {
  projectId?: number
  connectId?: string
}

/** `connect_id` names the grant this round trip will produce, BEFORE it exists — the wizard
 *  holds it across the browser trip and spends it on `link-repo` after Create. */
export interface GitHubStart {
  /**
   * WHERE CONNECT GOES: GitHub's OAuth authorize page — the door that always answers.
   *
   * BYTE-IDENTICAL TO `authorize_url` SINCE 2026-09-21, deliberately. This field held
   * `installations/select_target` for twelve days, on the argument that authorize shows an
   * already-authorized user no screen and so could never reach a second organisation. True,
   * and about the wrong job: Connect is the IDENTITY door, and `select_target` fails it in
   * the commonest case there is — with the App already installed on the account being picked,
   * github.com renders that installation's settings and never redirects back, so the poll can
   * only time out into `abandoned`.
   *
   * The field is kept rather than dropped because the cloud backend, the web bundle and the
   * desktop OTA bundle ship separately: every installed desktop app reads this key until it
   * takes a new bundle, so this is the key that has to be the working door.
   *
   * It grants no repository access, and does not need to — see `install_url`.
   */
  url: string
  /**
   * WHERE `incomplete` GOES: the App's install page, which is the only place on github.com
   * that grants repository access. Same signed state and same `connect_id` as `url`, so an
   * install started from here completes on the same callback naming the same grant.
   *
   * THE ONLY ONE OF THE THREE THAT IS A DIFFERENT PAGE, and a first connect no longer has to
   * find it: the server's callback chains here by itself when the token it just minted reaches
   * no installation. The two controls that open it by name are `incomplete`'s "Choose
   * repositories" and the Integrations kebab's "Add another organization…".
   */
  install_url: string
  /**
   * GitHub's OAuth authorize page, which answers with a code even when there is nothing left
   * to install. THE SAME STRING AS `url` since 2026-09-21 — this field is the name that says
   * which page it is, and `url` is the name every shipped surface already reads.
   *
   * It was the REPAIR door while `url` was the install page: `url` only authorized as a side
   * effect of INSTALLING, so it produced a code exactly once per installation. Install the App
   * any other way — by hand, by an org admin, or through a round trip whose callback failed —
   * and `url` had nothing to do: GitHub rendered the existing installation's settings and never
   * redirected back. The poll timed out into `abandoned`, whose "Try again" used to reopen the
   * same dead door, forever. Connect opens this page now, so that is a state a first press no
   * longer reaches — and "Try again" still names this field, because the two are different
   * sentences even where they are the same URL.
   */
  authorize_url: string
  connect_id: string
}

/** One row of the picker. Two fields on purpose: a GitHub repository object has ~90, and
 *  every extra one is a vendor detail the desktop plane then has to mirror forever.
 *
 *  `description` was the third and is gone — *"when list repo in dropdown.. we should not
 *  show description .. just name is enough"* (2026-09-09, on the real picker). It was fetched,
 *  trimmed, typed, mirrored and rendered so a row could carry a line of prose nobody picks a
 *  repository by. */
export interface GitHubRepo {
  full_name: string
  private: boolean
}

export interface GitHubRepos {
  status: GitHubGrant
  /** How many of this user's projects hold a COPY of this grant's token — exactly what
   *  `POST /github/disconnect/` revokes, so the confirm dialog can name it. Served rather than
   *  counted client-side: a surface sees the project it is on and the answer is about all of
   *  them, so the best a browser could say is 0 or 1. */
  linked_projects: number
  /** The connected account's `login`, so a surface can say WHO is connected — the row's own
   *  stored value, never the owner of the first repo (an installation can sit on an org).
   *  '' when there is no account, and for a `pending` grant: GitHub's `setup_action=request`
   *  redirect names nobody, so there is nothing to store. */
  account_login: string
  repos: GitHubRepo[]
}

/** `repo` comes back in the GRANT's casing, not the caller's — it is the string actually
 *  stored, and echoing what we sent would show a repo the backend did not save. */
export interface GitHubLinked {
  repo: string
  connection_id: number
}

/** What a disconnect actually destroyed. Reported back because the route is idempotent and
 *  the caller cannot see the other projects it reached into — and because a dialog that said
 *  "2 projects" over a result that removed 1 would be the lie the dialog exists to stop. */
export interface GitHubDisconnected {
  removed_projects: number
  account_removed: boolean
}
