// Reading the rows a scope has.
import { connectionService } from '../../../services/connectionService'
import type { ConnectionScope } from '../../../services/connectionService'
import type { Connection } from '../../../services/connectionTypes'
import { devtoolsService } from '../../../services'
import { isAppBackendHost } from '../../../utils/runnerStatus'
import { recordState } from './credentialState'

/** Shows the scope's rows. A GitHub on this computer that could not be checked when it was saved is
 *  asked about again, and the rows are read once more if it got an answer. */
export async function listRows(scope: ConnectionScope, workspaceId: number | null | undefined, show: (rows: Connection[]) => void) {
  const rows = await connectionService.list(scope)
  show(rows)
  if (!isAppBackendHost() || workspaceId == null || !rows.some(c => c.integration === 'github' && recordState(c) === 'unchecked')) return
  const now = await devtoolsService.getMyGithub(workspaceId).catch(() => null)
  if (now && now.state !== 'unchecked') await connectionService.list(scope).then(show, () => {})
}
