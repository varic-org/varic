// What the GitHub row says and offers, from the workspace's connection. Pure: node-tested.
import type { CodeHost, CodeHostRepo } from '../../../../services/codeHostTypes'

export type Tone = 'muted' | 'ok' | 'warn' | 'bad'
export type Fault = '' | 'refused' | 'install' | 'gone'
export type Action = 'connect' | 'token' | 'paste' | 'cancel' | 'addrepos' | 'turnon'
export type MenuItem = 'check' | 'addrepos' | 'addorg' | 'token' | 'replace' | 'switchapp' | 'disconnect'

export interface RowInput {
  host: CodeHost | null
  /** A Connect round trip is waiting on GitHub; `detail` is what it waits on, if anything. */
  waiting: boolean
  detail?: string
  checking: boolean
  laneOpen: boolean
}

export interface ButtonSpec { id: Action; label: string; variant: 'solid' | 'outline' | 'ghost' }

export interface RowView {
  sentence: string
  tone: Tone
  busy: boolean
  fault: Fault
  buttons: ButtonSpec[]
  menu: MenuItem[]
  showRepos: boolean
}

export const TONE_COLOR: Record<Tone, string> = {
  muted: 'fg.muted', ok: 'success.solid', warn: 'warning.solid', bad: 'danger.solid',
}

export const MENU_LABEL: Record<MenuItem, string> = {
  check: 'Check now',
  addrepos: 'Add repositories…',
  addorg: 'Add another organization…',
  token: 'Use a token instead',
  replace: 'Replace token',
  switchapp: 'Connect with GitHub instead',
  disconnect: 'Disconnect GitHub…',
}

export const WAITING = 'Waiting for GitHub. Finish in the window that opened.'
export const CHECKING = 'Checking with GitHub…'
export const PITCH = 'Lets Varic open pull requests in your repositories.'
export const ASK_ADMIN = 'Ask an admin to connect GitHub'
export const TURNED_OFF = 'GitHub is turned off. Runs get no GitHub until it’s turned on.'
/** Repositories shown before "Show all". */
export const REPOS_SHOWN = 8

const owner = (fullName: string) => fullName.split('/')[0]

/** The worst problem among the repositories: a project's unreachable repo, then an
 *  account the App is not installed on. */
export function repoFault(repos: readonly CodeHostRepo[]): { fault: Fault; repo?: CodeHostRepo } {
  const gone = repos.find(r => r.problem === 'gone')
  if (gone) return { fault: 'gone', repo: gone }
  const install = repos.find(r => r.problem === 'install')
  return install ? { fault: 'install', repo: install } : { fault: '' }
}

export function rowView(i: RowInput): RowView {
  const h = i.host
  const admin = Boolean(h?.can_manage)
  const app = Boolean(h?.app_available)
  const base = { busy: false, fault: '' as Fault, buttons: [] as ButtonSpec[], menu: [] as MenuItem[], showRepos: false }

  if (i.waiting) {
    return { ...base, sentence: i.detail || WAITING, tone: 'muted', busy: true,
      buttons: [{ id: 'cancel', label: 'Cancel', variant: 'ghost' }] }
  }
  if (!h?.connected) {
    if (!admin) return { ...base, sentence: ASK_ADMIN, tone: 'muted' }
    const buttons: ButtonSpec[] = i.laneOpen ? [] : app
      ? [{ id: 'token', label: 'Use a token instead', variant: 'ghost' }, { id: 'connect', label: 'Connect GitHub', variant: 'solid' }]
      : [{ id: 'token', label: 'Use a token', variant: 'solid' }]
    return { ...base, sentence: i.checking ? CHECKING : PITCH, tone: 'muted', busy: i.checking, buttons }
  }

  const token = h.via === 'token'
  const menu: MenuItem[] = ['check']
  if (admin) {
    if (token) menu.push('replace', ...(app ? ['switchapp' as const] : []))
    else menu.push('addrepos', 'addorg', 'token')
    menu.push('disconnect')
  }
  const busy = i.checking
  if (h.enabled === false) {
    return { ...base, menu: admin ? ['disconnect'] : [], tone: 'warn', sentence: TURNED_OFF,
      buttons: admin ? [{ id: 'turnon', label: 'Turn on', variant: 'solid' }] : [] }
  }
  if (h.state === 'invalid' || h.state === 'expired') {
    const fix: ButtonSpec[] = !admin ? [] : token
      ? [{ id: 'paste', label: 'Paste new token', variant: 'solid' }]
      : [{ id: 'connect', label: 'Connect GitHub', variant: 'solid' }]
    return { ...base, busy, menu, fault: 'refused', tone: 'bad', buttons: i.laneOpen ? [] : fix,
      sentence: busy ? CHECKING : token
        ? 'GitHub stopped accepting this token. Paste a new one.'
        : 'GitHub stopped accepting this connection. Connect GitHub again.' }
  }

  const who = `Connected as ${h.login || h.connected_by || 'GitHub'}`
  const { fault, repo } = repoFault(h.repos)
  const buttons: ButtonSpec[] = admin && !token ? [{ id: 'addrepos', label: 'Add repositories', variant: 'outline' }] : []
  const view = { ...base, busy, menu, fault, buttons, showRepos: true }
  if (busy) return { ...view, sentence: CHECKING, tone: 'muted' }
  if (fault === 'gone') return { ...view, tone: 'bad', sentence: `${who} · ${repo!.used_by[0] ?? repo!.full_name} can’t reach its repository` }
  if (fault === 'install') return { ...view, tone: 'warn', sentence: `${who} · ${repo!.full_name} needs Varic installed` }
  if (h.state === 'unchecked') {
    return { ...view, tone: 'warn', sentence: `${who} · ${h.error || 'Not checked yet'}` }
  }
  const n = h.repos.length
  return { ...view, tone: 'ok', sentence: `${who}${token ? ' with a token' : ''} · ${n} ${n === 1 ? 'repository' : 'repositories'}` }
}

export interface RepoLine { status: string; tone: Tone; fix: '' | 'install' | 'access'; fixLabel: string }

/** One repository's line under the row: who uses it, or its problem and the one fix. */
export function repoLine(r: CodeHostRepo, via: CodeHost['via'], admin: boolean): RepoLine {
  const users = r.used_by.join(', ')
  if (r.problem === 'install') {
    return { status: `Varic isn’t installed on ${owner(r.full_name)}`, tone: 'warn',
      fix: admin ? 'install' : '', fixLabel: `Install on ${owner(r.full_name)}` }
  }
  if (r.problem === 'gone') {
    return { status: `Varic can’t reach this anymore.${users ? ` Used by ${users}.` : ''}`, tone: 'bad',
      fix: admin && via === 'app' ? 'access' : '', fixLabel: 'Give access' }
  }
  return { status: users ? `Used by ${users}` : 'Not in a project yet', tone: 'muted', fix: '', fixLabel: '' }
}

/** Projects that use the connection, for the disconnect confirm. */
export function projectCount(repos: readonly CodeHostRepo[]): number {
  return new Set(repos.flatMap(r => r.used_by)).size
}

export function disconnectSentence(projects: number, via: CodeHost['via']): string {
  const uses = projects === 0 ? 'No project uses it.'
    : `${projects} ${projects === 1 ? 'project uses' : 'projects use'} it. `
      + `${projects === 1 ? 'It keeps its' : 'They keep their'} repository, but Varic can’t push or open pull requests until you connect again.`
  const revoke = via === 'app'
    ? 'This removes GitHub from Varic only. To revoke access on GitHub too, uninstall the Varic app there.'
    : 'This removes GitHub from Varic only. To revoke the token, delete it on GitHub.'
  return `${uses} ${revoke}`
}
