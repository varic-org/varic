import api from './axios'

/** `GET /api/version/`: the release this server is (services/backend/core/release.py). */
export interface ServerRelease {
  version: string
  min_app_version: string
  api_contract: number | null
  shell_contract: number
  runner_contract: number
}

export const versionService = {
  // Anonymous on the server: nothing here can 401, and a page must not navigate if it did.
  get: (): Promise<ServerRelease> =>
    api.get('/api/version/', { skipAuthRedirect: true }).then(r => r.data),
}
