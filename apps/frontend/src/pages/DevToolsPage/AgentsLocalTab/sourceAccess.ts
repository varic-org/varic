// The Sources card's rules (R777), React-free so a test can run them: how ticking and the access
// select change the setting. Which connections are sources, and why one can't be asked, is the
// backend's (`GET /api/agents/sources/`).
//
// Run: npm test -w apps/frontend  (test/agent_sources.test.mjs)
import type { AgentSources, SourceRow } from '../../../services/agentsLocalTypes'

export const EVERY: AgentSources = { ids: null, change: [] }

export type Access = 'read' | 'change'
export const ACCESS: { value: Access; label: string }[] = [
  { value: 'read', label: 'Read only' },
  { value: 'change', label: 'Read and write' },
]

export const CHANGE_NOTE = 'Every change asks first'
export const LIMITED_NOTE = 'Limited to chosen people. The agent uses it only when one of them asks.'
export const NO_ACCESS_NOTE = 'You don\'t have access to this source.'

/** A row's one quiet line under its name, the first that holds: this person can't use it,
 *  every change asks first, only chosen people can use it; '' for none. (A problem is said
 *  louder, in its place.) */
export const quietLine = (asks: boolean, limited: boolean | undefined, noAccess = false): string =>
  (noAccess ? NO_ACCESS_NOTE : asks ? CHANGE_NOTE : limited ? LIMITED_NOTE : '')

/** Whose access a run nobody asks for (a schedule, a webhook) uses: its builder's, while they
 *  are a member; else only sources open to everyone. */
export const builderLine = (builtBy: string | undefined): string =>
  (builtBy ? `Runs nobody asks for use ${builtBy}'s access.` : 'Runs nobody asks for use only sources open to everyone.')
/** A database's access, fixed: its queries run in a transaction that is always rolled back. */
export const DATABASE_ACCESS = 'Read only'
export const DATABASE_TAG = 'database'
export const LATER_ON = 'Ticks every source, now and later. New ones start Read only.'
export const LATER_OFF = 'Only the sources ticked above.'
export const LATER_LOCKED = 'Only someone who can use every source can turn this on.'
export const LATER_TURNED_OFF = 'Include sources connected later is off: only the ticked sources.'
export const READ_NOTE = 'Read only: it runs only the tools a source marks as read-only. A source that marks none needs Read and write, and then each call asks first. A database is always read only.'
export const WRITE_NOTE = 'Read and write: each change waits for someone to allow it, here or in Slack.'
export const EMPTY_HEADLINE = 'No sources connected yet'
export const EMPTY_BODY = 'Connect Sentry, Linear, your own server or a database in Integrations, and this agent can look things up there.'
export const FAILED = 'Couldn’t load this project’s sources. Reload the page to try again.'

/** A row that can't be asked links to it in Integrations. */
export const FIX = 'Open in Integrations'

export const ticked = (s: AgentSources, id: string): boolean => s.ids === null || s.ids.includes(id)
export const accessOf = (s: AgentSources, id: string): Access => (s.change.includes(id) ? 'change' : 'read')

/** Untick one: include-later goes off, and the rest stay ticked. Re-ticking every row by hand
 *  never turns it back on. */
export function tick(s: AgentSources, all: string[], id: string, on: boolean): AgentSources {
  const ids = s.ids ?? all
  return { ...s, ids: on ? [...new Set([...ids, id])] : ids.filter(x => x !== id) }
}

/** Turning "include later" on would add sources this person can't use: locked for them while
 *  it is off. Off stays theirs to choose: it keeps every tick, theirs or not. */
export const laterLocked = (rows: Pick<SourceRow, 'no_access'>[], s: AgentSources): boolean =>
  s.ids !== null && rows.some(r => r.no_access)

/** On: every source, now and later. Off: exactly the ones ticked now. */
export const includeLater = (s: AgentSources, all: string[], on: boolean): AgentSources =>
  ({ ...s, ids: on ? null : s.ids ?? [...all] })

export const setAccess = (s: AgentSources, id: string, access: Access): AgentSources =>
  ({ ...s, change: access === 'change' ? [...new Set([...s.change, id])] : s.change.filter(x => x !== id) })

/** The workspace's Integrations, scrolled to Sources (and to one row, with `conn`). */
export const sourcesHref = (conn?: number): string =>
  `/devtools?tab=integrations&section=sources${conn ? `&conn=${conn}` : ''}`

/** The resolver's reason as a row's second line: a sentence, first letter up. */
export const problemLine = (reason: string): string => reason.charAt(0).toUpperCase() + reason.slice(1)
