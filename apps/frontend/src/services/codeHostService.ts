import api from './axios'
import type { CodeHost, CodeHostId, ProjectRepository, RepoCheck } from './codeHostTypes'

export * from './codeHostTypes'

const BASE = '/api/agent/workflow'
const ws = (workspaceId?: number) => (workspaceId ? { workspace_id: workspaceId } : {})

export const codeHostService = {
  /** `repos` false skips the repository list: who is connected, nothing more. */
  list: (workspaceId?: number, repos = true): Promise<CodeHost[]> =>
    api.get(`${BASE}/code-hosts/`, { params: { ...ws(workspaceId), ...(repos ? {} : { repos: 0 }) } })
      .then(r => r.data as CodeHost[]),

  /** Checked against the account before it is saved; a refused token is a 400. */
  saveToken: (host: CodeHostId, token: string, workspaceId?: number): Promise<CodeHost> =>
    api.post(`${BASE}/code-hosts/${host}/token/`, { ...ws(workspaceId), token }).then(r => r.data as CodeHost),

  check: (host: CodeHostId, workspaceId?: number): Promise<CodeHost> =>
    api.post(`${BASE}/code-hosts/${host}/check/`, ws(workspaceId)).then(r => r.data as CodeHost),

  /** Answers how many projects used the connection. */
  disconnect: (host: CodeHostId, workspaceId?: number): Promise<{ projects: number }> =>
    api.delete(`${BASE}/code-hosts/${host}/`, { params: ws(workspaceId) }).then(r => r.data as { projects: number }),

  checkRepo: (host: CodeHostId, fullName: string, workspaceId?: number): Promise<RepoCheck> =>
    api.post(`${BASE}/code-hosts/${host}/repos/check/`, { ...ws(workspaceId), full_name: fullName })
      .then(r => r.data as RepoCheck),

  /** 200 once the round trip's grant is the workspace's GitHub; 409 `{status, detail}` until then. */
  useGrant: (connectId: string, workspaceId?: number): Promise<CodeHost> =>
    api.post(`${BASE}/code-hosts/github/use-grant/`, { ...ws(workspaceId), connect_id: connectId })
      .then(r => r.data as CodeHost),

  repository: (projectId: number): Promise<ProjectRepository> =>
    api.get(`/api/devtools/projects/${projectId}/repository/`).then(r => r.data as ProjectRepository),

  setRepository: (projectId: number, host: CodeHostId, fullName: string): Promise<ProjectRepository> =>
    api.put(`/api/devtools/projects/${projectId}/repository/`, { host, full_name: fullName })
      .then(r => r.data as ProjectRepository),

  checkRepository: (projectId: number): Promise<ProjectRepository> =>
    api.post(`/api/devtools/projects/${projectId}/repository/check/`).then(r => r.data as ProjectRepository),
}
