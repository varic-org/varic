/** Who Varic acts as on GitHub, for every project in a workspace. */
export type GitHubIdentity = 'varic' | 'account'

/** Whether Varic can act on one project's repository now, asked of GitHub. */
export interface VaricOnGitHub {
  state: 'ready' | 'not_configured' | 'not_connected' | 'no_push' | 'not_installed' | 'no_permission' | 'unknown'
  /** `state` in words, '' when ready. */
  reason: string
  repo: string
  /** The connected account's GitHub login, '' when not known. */
  account_login: string
}
