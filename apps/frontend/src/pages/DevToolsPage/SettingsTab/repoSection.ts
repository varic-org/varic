// What project Settings › Repository says. Pure, so it is node-tested (test/repo_step.test.mjs).
import type { CodeHost, ProjectRepository } from '../../../services/codeHostTypes'
import { agoPhrase } from '../HowToRunTab/unwatchedCopy'

export type RepoRowState = 'loading' | 'unconnected' | 'off' | 'none' | 'ok' | 'gone' | 'unchecked' | 'checking'

export const REPO_COPY = {
  unconnected: 'GitHub isn’t connected yet.',
  askAdmin: 'Ask an admin to connect GitHub',
  gone: 'Varic can’t reach this repository anymore.',
  unchecked: 'Not checked yet',
  checking: 'Checking…',
  none: 'No repository yet.',
  noneLocal: 'Optional. Without one, work stays on this computer.',
  off: 'GitHub is turned off. Turn it on in Integrations.',
  resets: 'Changing the repository resets the branch Varic starts from to its default.',
  fix: 'Fix in Integrations',
} as const

export function repoRowState(repo: ProjectRepository | null, host: CodeHost | null, checking: boolean): RepoRowState {
  if (checking) return 'checking'
  if (!repo || !host) return 'loading'
  if (!host.connected) return 'unconnected'
  if (host.enabled === false) return 'off'
  if (!repo.full_name) return 'none'
  if (repo.state === 'unconnected') return 'unconnected'
  if (repo.state === 'ok') return 'ok'
  if (repo.state === 'refused') return 'gone'
  return 'unchecked'
}

/** The row's second line and its tone. */
export function repoSentence(state: RepoRowState, repo: ProjectRepository | null, local: boolean, canManage: boolean, now: number): { text: string; tone: 'muted' | 'ok' | 'bad' } {
  switch (state) {
    case 'ok': {
      const when = agoPhrase(repo?.checked_at ?? undefined, now)
      return { text: when ? `Varic can push here · checked ${when}` : 'Varic can push here', tone: 'ok' }
    }
    case 'gone': return { text: REPO_COPY.gone, tone: 'bad' }
    case 'unchecked': return { text: REPO_COPY.unchecked, tone: 'muted' }
    case 'checking': return { text: REPO_COPY.checking, tone: 'muted' }
    case 'unconnected': return { text: canManage ? REPO_COPY.unconnected : REPO_COPY.askAdmin, tone: 'muted' }
    case 'off': return { text: REPO_COPY.off, tone: 'muted' }
    case 'none': return { text: local ? REPO_COPY.noneLocal : REPO_COPY.none, tone: 'muted' }
    default: return { text: '', tone: 'muted' }
  }
}

/** "From GitHub (<login>), connected in Integrations." — split so "Integrations" can be a link. */
export function fromFooter(host: CodeHost): string {
  return host.login ? `From ${host.label} (${host.login}), connected in ` : `From ${host.label}, connected in `
}
