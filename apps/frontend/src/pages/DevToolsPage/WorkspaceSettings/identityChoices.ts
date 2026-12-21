// What "Act on GitHub as Varic" says about the workspace's repositories. React-free, so
// test/github_identity.test.mjs runs it.
import type { VaricOnGitHub } from '../../../services/devtoolsService/githubIdentityTypes'

export interface RepoProject { id: number; github_repo?: string | null; workspace_id?: number | null }

/** One project per repository of this workspace: two projects on one repository ask once. */
export function reposOf<P extends RepoProject>(projects: P[], workspaceId: number): P[] {
  const seen = new Set<string>()
  return projects.filter(p => {
    const repo = (p.github_repo ?? '').trim().toLowerCase()
    if (p.workspace_id !== workspaceId || !repo || seen.has(repo)) return false
    seen.add(repo)
    return true
  })
}

export interface RepoCheck { projectId: number; repo: string; check: VaricOnGitHub | null }
export interface RepoProblem { projectId: number; repo: string; text: string; install: boolean }
export interface Standing { ok: boolean; summary: string; problems: RepoProblem[]; noRepo: boolean }

/** Said while no project of the workspace names a GitHub repository: the switch has nothing to act on yet. */
export const NO_REPO = 'No project here uses GitHub yet. This applies once one does.'

/** Where Varic stands across the workspace's repositories. A server without the App's key is one
 *  fact about the server, said once. `check` null = the question itself failed. */
export function standing(checks: RepoCheck[]): Standing {
  if (!checks.length) return { ok: false, summary: NO_REPO, problems: [], noRepo: true }
  const unset = checks.find(c => c.check?.state === 'not_configured')
  if (unset) return { ok: false, summary: `${unset.check?.reason ?? ''} Your connected account is used.`, problems: [], noRepo: false }
  const problems = checks.filter(c => c.check?.state !== 'ready').map(c => ({
    projectId: c.projectId,
    repo: c.check?.repo || c.repo,
    text: c.check?.state === 'not_installed' ? 'Not installed' : c.check?.reason ?? 'Couldn’t check',
    install: c.check?.state === 'not_installed',
  }))
  const total = checks.length
  if (!problems.length) return { ok: true, summary: `Ready on ${total === 1 ? 'your repository' : `all ${total} repositories`}`, problems, noRepo: false }
  return {
    ok: false, problems, noRepo: false,
    summary: `${problems.length} of ${total} ${total === 1 ? 'repository' : 'repositories'} still ${problems.length === 1 ? 'uses' : 'use'} your connected account`,
  }
}

export interface Outcome { on: boolean; label: 'On' | 'Off'; text: string; example: string }

/** What each side of the switch does on GitHub, with what a reader there sees. Both are always
 *  shown: the choice is made by comparing them. `login` '' = not known. */
export function outcomes(login: string): Outcome[] {
  const who = login ? `@${login}` : 'your connected GitHub account'
  return [
    {
      on: true, label: 'On',
      text: `Pull requests and comments come from Varic, so ${login ? who : 'the person who connected GitHub'} can review and approve them.`,
      example: 'Varic opened this pull request. Requested by Ada in Varic.',
    },
    {
      on: false, label: 'Off',
      text: `Pull requests and comments come from ${who}. GitHub won’t let that account approve its own pull requests.`,
      example: `${login || 'your-account'} opened this pull request. Requested by Ada in Varic.`,
    },
  ]
}
