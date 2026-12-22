// The Connect GitHub round trip's start, and the address a signed-out browser is sent back to.
// GitHub redirects a browser to `oauth/callback/`; nothing here calls it.
import api from './axios'

export type { GitHubStart } from './githubTypes'
import type { GitHubStart } from './githubTypes'

// The router's mount point: `check_api_parity.py` resolves `const BASE` and skips the bare prefix.
const BASE = '/api/agent/workflow'

/** Whether the desktop app around this page can finish a connection itself, on its own sign-in
 *  (apps/desktop/lib/cloud-preload.js). An app that does not say so gets the browser sign-in. */
export const appFinishesGitHub = (): boolean =>
  typeof window !== 'undefined' && !!window.varicCloudHandsBack?.includes('github')

export const githubService = {
  /**
   * The consent URL to open, and the `connect_id` naming the grant it will produce. Always a
   * full round trip: GitHub's account picker is the only place a person chooses which account.
   * `desktop` is sent by the hosted page inside the desktop app, whose consent opens in the
   * system browser; `handoff` goes with it when that app can finish the connection itself.
   */
  oauthStart: (desktop = false): Promise<GitHubStart> =>
    api.get(`${BASE}/github/oauth/start/`, {
      params: { ...(desktop ? { desktop: 1 } : {}), ...(desktop && appFinishesGitHub() ? { handoff: 1 } : {}) },
    }).then(r => r.data as GitHubStart),

  /** Where a browser takes the callback again once it is signed in (`pages/GitHubFinishPage.tsx`).
   *  `resumed=1` stops a loop: an arrival still anonymous is refused rather than sent to sign in. */
  callbackResumeUrl: (query: string): string =>
    `${api.defaults.baseURL ?? ''}${BASE}/github/oauth/callback/?${query}&resumed=1`,
}
