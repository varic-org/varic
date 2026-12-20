// Where Workspace settings › Branches & PRs reads, previews and saves: the workspace's own backend.
import { devtoolsService } from '../../../services'
import type { NamingPreview, NamingTemplates } from '../../../services/devtoolsService'

export interface NamingSource {
  saved: NamingTemplates
  /** Which workspace this is: a read again of the same one keeps the half-written draft; a save
   *  of another one is not shown as this one's. */
  key: string
  save: (naming: NamingTemplates) => Promise<NamingTemplates>
  preview: (branch: string, prTitle: string, commit: string, signal?: AbortSignal) => Promise<NamingPreview>
}

/** The same workspace's naming, read again. */
export const sameNaming = (a: NamingSource | null, b: NamingSource | null): boolean => !!a && !!b && a.key === b.key

export async function loadNaming(localId: number): Promise<NamingSource> {
  return {
    saved: await devtoolsService.getNaming(localId), key: String(localId),
    save: n => devtoolsService.saveNaming(localId, n),
    preview: (b, t, c, signal) => devtoolsService.previewNaming(localId, b, t, c, signal),
  }
}
