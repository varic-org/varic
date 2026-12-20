// The four calls behind "Connect GitHub" (`agentbuilder/api_workflow_github_oauth.py`,
// `api_workflow_github_repos.py`; the callback lives in
// `api_workflow_github_oauth_callback.py`). The fifth route, `oauth/callback/`, is never
// CALLED from here: GitHub redirects a browser to it, and `callbackResumeUrl` only builds the
// address for a browser to be sent back to.
import api from './axios'

export * from './githubTypes'
import type {
  GitHubDisconnected, GitHubLinked, GitHubRepos, GitHubScope, GitHubStart,
} from './githubTypes'

/** The scope on the wire. Empty keys are DROPPED rather than sent blank: an absent hint and
 *  a blank one mean the same thing to the server, and sending both shapes would give the
 *  parity check and the desktop proxy two things to mirror instead of one. */
const scoped = (s: GitHubScope) => ({
  ...(s.projectId ? { project_id: s.projectId } : {}),
  ...(s.connectId ? { connect_id: s.connectId } : {}),
})

// The ROUTER's mount point, not `…/github`. `check_api_parity.py` resolves `const BASE` and
// then skips the bare prefix as the declaration it is — so a BASE that stops at a segment
// neither plane serves as a route (`/github` is not one) is reported as a call to a path that
// exists nowhere. Every neighbour here stops at a real route or at the mount point.
const BASE = '/api/agent/workflow'

/** Whether the desktop app around this page can finish a connection itself, on its own sign-in
 *  (apps/desktop/lib/cloud-preload.js). An app that does not say so gets the browser sign-in. */
export const appFinishesGitHub = (): boolean =>
  typeof window !== 'undefined' && !!window.varicCloudHandsBack?.includes('github')

export const githubService = {
  /**
   * The consent URL to open, and the `connect_id` naming the grant it will produce.
   *
   * ALWAYS A FULL ROUND TRIP. There is no "you already connected" short circuit here or on
   * the server, and there must not be one: GitHub's own account picker is the only place a
   * person can choose WHICH account, so reusing a grant would make a second one unreachable.
   *
   * `project_id` only steers the browser back to where it started, so it is optional — the
   * create wizard runs before any project exists.
   *
   * `desktop` is said by ONE caller — the hosted page inside the desktop app, whose consent
   * screen opens in the system browser — and is sent only when true, so every other start is
   * the request it always was. It chooses where that browser is returned to, nothing more.
   * `handoff` goes with it when that app can finish the connection itself.
   */
  oauthStart: (projectId?: number, desktop = false): Promise<GitHubStart> =>
    api.get(`${BASE}/github/oauth/start/`, {
      params: { ...(projectId ? { project_id: projectId } : {}), ...(desktop ? { desktop: 1 } : {}),
        ...(desktop && appFinishesGitHub() ? { handoff: 1 } : {}) },
    }).then(r => r.data as GitHubStart),

  /**
   * Where to send a browser to take the callback AGAIN, now that it is signed in
   * (`pages/GitHubFinishPage.tsx`). An address, not a request: the callback answers with
   * redirects the browser has to follow. `resumed=1` is what stops a loop — an arrival that
   * is still anonymous is refused instead of being sent to sign in a second time.
   *
   * On the API base, like every call here: the page's own origin is not always the API's.
   */
  callbackResumeUrl: (query: string): string =>
    `${api.defaults.baseURL ?? ''}${BASE}/github/oauth/callback/?${query}&resumed=1`,

  /** What THIS SURFACE's grant covers — see `GitHubScope`. An unscoped call is not "the
   *  user's account", it is `unset`: the create wizard asks that way on purpose, so it says
   *  "Not connected" until a connect completes in that wizard session. */
  repos: (scope: GitHubScope = {}): Promise<GitHubRepos> =>
    api.get(`${BASE}/github/repos/`, { params: scoped(scope) }).then(r => r.data as GitHubRepos),

  /**
   * Make the grant a consent screen just produced (`connectId`) THE workspace's GitHub — the
   * workspace of `projectId` when given, else the active one. A workspace holds one GitHub
   * (R617); this replaces its token in place.
   */
  useGrant: (connectId: string, projectId?: number): Promise<{ connection_id: number }> =>
    api.post(`${BASE}/github/use-grant/`, {
      connect_id: connectId, ...(projectId !== undefined ? { project_id: projectId } : {}),
    }).then(r => r.data as { connection_id: number }),

  /**
   * Point one project at one repository its workspace's GitHub grants. Sets the project's repo
   * and nothing else: the token is the workspace's (`useGrant`, or Integrations). The backend
   * re-reads the grant and 404s a `full_name` it does not cover.
   */
  linkRepo: (projectId: number, fullName: string): Promise<GitHubLinked> =>
    api.post(`${BASE}/github/link-repo/`, { project_id: projectId, full_name: fullName })
      .then(r => r.data as GitHubLinked),

  /**
   * Destroy ONE grant AND every project's copy of its token.
   *
   * IT IS TOLD WHICH. It used to take nothing, because a person had one GitHub identity;
   * now they may hold several and an untargeted delete would revoke a work account because
   * somebody disconnected a personal one. The scope is the same one every call here takes.
   *
   * Still wider than one project, because the record it destroys is: every project holding a
   * copy of THAT grant loses it, which is why the confirm dialog names the account and the
   * count. GitHub is the workspace's (R617): there is no per-project removal.
   */
  disconnect: (scope: GitHubScope = {}): Promise<GitHubDisconnected> =>
    api.post(`${BASE}/github/disconnect/`, {
      project_id: scope.projectId ?? null, connect_id: scope.connectId ?? '',
    }).then(r => r.data as GitHubDisconnected),
}
