// The devtools API surface, split by domain (PR #476). Every module holds the calls
// for one area plus the wire types they answer with; this barrel is the public face,
// so `services/devtoolsService` keeps resolving exactly as it did when it was one file.
export * from './streamTypes'
export * from './chatTypes'
export * from './projectTypes'
export * from './harnessTypes'
export * from './credentialTypes'
export * from './streamingApi'
export * from './runnerApi'
export * from './chatApi'
export * from './authApi'
export * from './workspacesApi'
export * from './projectsApi'
export * from './streamsApi'
export * from './workersApi'
export * from './boxMoveApi'

import { streamingApi } from './streamingApi'
import { runnerApi } from './runnerApi'
import { chatApi } from './chatApi'
import { authApi } from './authApi'
import { workspacesApi } from './workspacesApi'
import { projectsApi } from './projectsApi'
import { streamsApi } from './streamsApi'
import { workersApi } from './workersApi'
import { boxMoveApi } from './boxMoveApi'

export const devtoolsService = {
  ...chatApi,
  ...runnerApi,
  ...streamingApi,
  ...authApi,
  ...workspacesApi,
  ...projectsApi,
  ...streamsApi,
  ...workersApi,
  ...boxMoveApi,
}
