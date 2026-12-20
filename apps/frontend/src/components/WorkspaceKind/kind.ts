import { isAppBackendHost } from '../../utils/runnerStatus'

/** Where a workspace lives and runs: on this computer, or on a Varic server. */
export type WorkspaceKind = 'local' | 'cloud'

export const KIND_WORD: Record<WorkspaceKind, string> = { local: 'Local', cloud: 'Cloud' }

/** The kind of the workspace this page belongs to. */
export const kindHere = (): WorkspaceKind => (isAppBackendHost() ? 'local' : 'cloud')

/** "Local · this computer", "Cloud · app.varic.ai"; the word alone while the server is unknown. */
export const placeText = (kind: WorkspaceKind, host = ''): string =>
  kind === 'local' ? 'Local · this computer' : host ? `Cloud · ${host}` : 'Cloud'
