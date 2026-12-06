// Where the one harness picker (`HarnessSection`) reads and writes its harnesses. The default is
// this server's own (`harnessStore`): a person's harnesses, or -- with `team` -- the workspace's
// TEAM harnesses, made with its `workspace_id`. The desktop app's team line hands in one that
// goes through the shell to the Varic server instead (`WorkspaceSettings/HarnessHolders`).
import { devtoolsService } from '../../../services'
import type { Harness, HarnessInput, HarnessList } from '../../../services/devtoolsService'

export interface HarnessStore {
  list: () => Promise<HarnessList>
  create: (data: HarnessInput) => Promise<Harness>
  update: (id: string, data: HarnessInput) => Promise<Harness>
  remove: (id: string) => Promise<void>
}

export function harnessStore(projectId: number | null, workspaceId: number | null, team = false): HarnessStore {
  return {
    list: () => devtoolsService.listHarnesses(projectId, workspaceId),
    create: data => devtoolsService.createHarness(projectId, team && workspaceId !== null ? { ...data, workspace_id: workspaceId } : data),
    update: (id, data) => devtoolsService.updateHarness(projectId, id, data),
    remove: id => devtoolsService.deleteHarness(projectId, id),
  }
}
