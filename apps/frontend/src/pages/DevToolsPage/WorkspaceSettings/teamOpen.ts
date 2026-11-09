import { currentLook, openCloud, withLook } from '../../../utils/cloudProjects'

/** Open a team page on the Varic server over this one. Resolves '' when it opened, else the
 *  sentence to show. */
export function openTeam(path: string): Promise<string> {
  const open = window.varic?.openCloud
  if (!open) return Promise.resolve('This needs the Varic desktop app.')
  return openCloud(open, withLook(path, currentLook(document.documentElement)))
}
