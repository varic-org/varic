// `GET /github/oauth/start/` (`agentbuilder/api_workflow_github_oauth.py`).

/** `connect_id` names the grant this round trip will produce, before it exists. */
export interface GitHubStart {
  /** GitHub's authorize page: Connect GitHub opens it. */
  url: string
  /** The App's install page: the only page that grants repository access (Add repositories,
   *  Add another organization). Same state and `connect_id` as `url`. */
  install_url: string
  /** The same page as `url`, named for what it is. */
  authorize_url: string
  connect_id: string
}
