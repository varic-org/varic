// What the wizard's Repository step shows and whether it lets the person continue. Pure, so
// it is node-tested (test/repo_step.test.mjs).
import type { CodeHost, RepoCheck } from '../../../services/codeHostTypes'

/** Integrations, opened on GitHub. */
export const INTEGRATIONS_GITHUB = '/devtools?tab=integrations&section=github'

export const COPY = {
  title: 'Connect GitHub to pick a repository',
  body: 'You do this once for the whole workspace. Every project picks from the same connection.',
  connect: 'Connect GitHub',
  useToken: 'Use a token',
  tokenHint: 'Using a token?',
  tokenLink: 'Add it in Integrations',
  askAdmin: 'Ask an admin to connect GitHub',
  askBody: 'An admin connects GitHub once for the whole workspace.',
  off: 'GitHub is turned off. Turn it on in Integrations to pick a repository.',
  waiting: 'Waiting for GitHub. Finish in the window that opened.',
  missing: 'Missing one?',
  addRepos: 'Add repositories',
  manage: 'Manage in Integrations',
  noRepos: 'GitHub gave Varic no repositories yet.',
} as const

export type RepoView = 'loading' | 'connect' | 'ask' | 'off' | 'waiting' | 'list'

/** `connect`: an admin, GitHub not connected. `ask`: anyone else. */
export function repoView(host: CodeHost | null, loading: boolean, waiting: boolean): RepoView {
  if (waiting) return 'waiting'
  if (!host) return loading ? 'loading' : 'connect'
  if (!host.connected) return host.can_manage ? 'connect' : 'ask'
  return host.enabled === false ? 'off' : 'list'
}

/** The line under the list once a repository is picked. `running` while the check is asked. */
export function checkLine(pick: string, check: RepoCheck | null, running: boolean): { text: string; tone: 'muted' | 'ok' | 'bad' } {
  if (!pick) return { text: '', tone: 'muted' }
  if (running || !check || check.full_name !== pick) return { text: `Checking access to ${pick}…`, tone: 'muted' }
  if (check.state === 'ok') return { text: `Varic can push to ${pick}.`, tone: 'ok' }
  if (check.state === 'refused') return { text: check.error || `Varic can’t push to ${pick}.`, tone: 'bad' }
  return { text: `Not checked yet: GitHub couldn’t be reached. Varic checks ${pick} again later.`, tone: 'muted' }
}

/** Continue waits for a pick whose push check did not refuse. Unreachable never blocks. */
export function repoReady(pick: string, check: RepoCheck | null, running: boolean): boolean {
  return !!pick && !running && !!check && check.full_name === pick && check.state !== 'refused'
}

/** "From GitHub · <login>". */
export function fromLine(host: CodeHost): string {
  return host.login ? `From ${host.label} · ${host.login}` : `From ${host.label}`
}
