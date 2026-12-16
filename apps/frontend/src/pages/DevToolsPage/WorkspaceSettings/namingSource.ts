// Where Workspace settings › Branches & PRs reads, previews and saves. On the desktop app signed
// in to a Varic server: that server's workspace, through the shell -- cloud work mints its names
// there -- and only its admins may change it. Otherwise (no shell, not signed in, no hosted
// workspace): this computer's, which local projects mint from.
import { devtoolsService } from '../../../services'
import { hasTeamBridge, teamService } from '../../../services/teamService'
import type { NamingPreview, NamingTemplates } from '../../../services/devtoolsService'

export interface NamingSource {
  saved: NamingTemplates
  /** The hosted workspace edited, or null: this computer's. */
  hosted: number | null
  /** Which workspace this is (`hosted:<id>` or `local:<id>`): a read again of the same one keeps
   *  the half-written draft; a save of another one is not shown as this one's. */
  key: string
  /** Not an admin of the hosted workspace: shown, never changed. */
  readOnly: boolean
  save: (naming: NamingTemplates) => Promise<NamingTemplates>
  preview: (branch: string, prTitle: string, commit: string, signal?: AbortSignal) => Promise<NamingPreview>
}

/** The same workspace's naming, read again (a team-pass push, a hand-back from the hosted view). */
export const sameNaming = (a: NamingSource | null, b: NamingSource | null): boolean => !!a && !!b && a.key === b.key

export async function loadNaming(localId: number): Promise<NamingSource> {
  if (hasTeamBridge()) {
    const got = await teamService.naming()
    const ws = got.workspace
    if (got.data && ws) {
      return {
        saved: got.data, hosted: ws, key: `hosted:${ws}`, readOnly: got.role !== 'owner' && got.role !== 'admin',
        save: n => teamService.saveNaming(ws, n),
        preview: (b, t, c) => teamService.previewNaming(ws, b, t, c),
      }
    }
    // Signed in, the server unread: this computer's naming is not what cloud work uses.
    if (!got.signedIn && got.error) throw new Error(got.error)
  }
  return {
    saved: await devtoolsService.getNaming(localId), hosted: null, key: `local:${localId}`, readOnly: false,
    save: n => devtoolsService.saveNaming(localId, n),
    preview: (b, t, c, signal) => devtoolsService.previewNaming(localId, b, t, c, signal),
  }
}
