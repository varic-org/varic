// Wire shapes of `agentbuilder/api_workflow_code_hosts.py` and
// `devtools/api/project_repository.py`. A repository is always host + full name.

export type CodeHostId = 'github'

export interface CodeHostRepo {
  full_name: string
  private: boolean
  push: boolean
  /** Names of the projects that use this repository. */
  used_by: string[]
  /** 'gone': a project's repository Varic can no longer reach. 'install': the GitHub App is
   *  not installed on the account that owns it. */
  problem: '' | 'gone' | 'install'
}

export interface CodeHost {
  host: CodeHostId
  label: string
  connected: boolean
  via: '' | 'app' | 'token'
  login: string
  connected_by: string
  /** The account verdict; '' when not connected. */
  state: '' | 'valid' | 'invalid' | 'expired' | 'unchecked'
  error: string
  checked_at: string | null
  repos: CodeHostRepo[]
  repos_error: string
  can_manage: boolean
  /** A GitHub App is configured, so Connect GitHub can run here. */
  app_available: boolean
  /** False when the connection is turned off: runs get no token from it. */
  enabled: boolean
  connection_id: number | null
}

export interface RepoCheck {
  full_name: string
  /** 'unchecked': the host could not be reached; saved and checked again later. */
  state: 'ok' | 'refused' | 'unchecked'
  error: string
}

export interface ProjectRepository {
  host: CodeHostId | ''
  full_name: string
  /** 'unconnected': the workspace's connection is gone or turned off. */
  state: '' | 'ok' | 'refused' | 'unchecked' | 'unconnected'
  error: string
  checked_at: string | null
  web_url: string
}

/** What a Connect round trip still waits on (use-grant's 409). */
export type GrantWait = 'unset' | 'pending' | 'incomplete' | 'revoked'
