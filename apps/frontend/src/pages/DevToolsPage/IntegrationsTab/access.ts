// WHO CAN USE A CONNECTION — every word the Integrations page and its dialog say about it, and
// the decisions behind the dialog's list, without React (test/connection_access.test.mjs).
//
// A connection is open to everyone in the workspace or limited to chosen people. The server
// decides who may use and who may decide; this leaf only turns its answer into rows and words.
import type { Connection, ConnectionAccess, ConnectionAccessIn } from '../../../services/connectionTypes'
import { accessHere, canUse, isLimited } from '../../../utils/connectionAccess'

export const WHO_CHOSEN = 'Chosen people'
/** Also for agents only: owners, admins and whoever added it can always use it. */
export const WHO_AGENTS = 'Chosen people and agents'
export const WHO_EVERYONE = 'Everyone'
export const CLOSED_SENTENCE = 'Only chosen people can use this. Ask a workspace admin to add you.'
/** The row button that opens "Who can use this". */
export const SHARE = 'Share'

export interface Who {
  label: string
  limited: boolean
}

/** The pill on a row's title line, for someone who can use it; null for a row closed to them
 *  and wherever nothing can be limited (a Local workspace). */
export function whoOf(row: Connection): Who | null {
  if (!accessHere() || !canUse(row)) return null
  if (isLimited(row)) return { label: row.has_agents ? WHO_AGENTS : WHO_CHOSEN, limited: true }
  return { label: WHO_EVERYONE, limited: false }
}

/** What a row closed to its reader is called: its details are not sent. */
export function closedType(row: Connection): string {
  return row.kind === 'database' ? 'Database' : 'Source'
}

export function closedMark(row: Connection): string {
  const cfg = row.public_config ?? {}
  const engine = typeof cfg.engine === 'string' ? cfg.engine.trim().toLowerCase() : ''
  const preset = typeof cfg.preset === 'string' ? cfg.preset.trim() : ''
  return engine || preset || row.integration
}

export const COPY = {
  title: (name: string) => `Who can use ${name}`,
  sub: 'In AI Chat, agents and workflows.',
  group: 'Who can use this',
  everyone: 'Everyone in the workspace',
  chosen: 'Only people I pick',
  list: 'People who can use this',
  search: 'Search people',
  noMatch: (query: string) => `No one matches "${query}".`,
  nobody: 'Nobody else is in this workspace yet.',
  addPeople: 'Add people',
  warning: (name: string) =>
    `Anything nobody sent — a Slack message, a schedule, a webhook, a workflow running on its own — will run without ${name}.`,
  cancel: 'Cancel',
  save: 'Save',
  close: 'Close',
  retry: 'Try again',
  savedChosen: (name: string) => `Only the people you picked can use ${name} now.`,
  savedEveryone: (name: string) => `Everyone in the workspace can use ${name} now.`,
  saveFailed: (name: string) => `Couldn't save who can use ${name}. Nothing changed — try again.`,
  gone: (name: string) => `${name} is no longer yours to change.`,
  loadFailed: (name: string) => `Couldn't load who can use ${name}.`,
  teamFailed: "Couldn't load the rest of the team.",
  agents: 'Agents that can use it',
  pickAgents: 'Pick agents',
  agentsHelp: (name: string) =>
    `Anyone who talks to these agents — in Varic, in Slack or through a webhook — can get answers from ${name} through them.`,
  noAgents: 'No agents in this workspace yet.',
  agentGone: 'Its project was deleted — untick to remove',
  agentsFailed: "Couldn't load agents.",
  agentsLoading: 'Loading agents…',
  warningAgents: (name: string) =>
    `Anything nobody sent — a Slack message, a schedule, a webhook, a workflow running on its own — will run without ${name}, except messages to these agents.`,
  savedChosenAgents: (name: string) => `Only the people and agents you picked can use ${name} now.`,
}

export type Choice = 'everyone' | 'restricted'

export interface Draft {
  choice: Choice
  /** The people ticked, never the ones who always can. */
  ticked: number[]
  /** The agents picked. */
  agents: number[]
}

/** A person of the workspace, as the roster lists them. */
export interface Candidate {
  user_id: number
  username: string
  email: string
  status: string
}

export interface PersonRow {
  userId: number
  name: string
  email: string
  checked: boolean
  /** Always can: drawn ticked and never changed. */
  fixed: boolean
  badge: string
  suspended: boolean
}

export interface People {
  rows: PersonRow[]
  /** How many people could be ticked or unticked, whatever the search says. */
  pickable: number
  /** The search matches none of them. */
  noMatch: boolean
}

const byName = <T extends { username: string }>(a: T, b: T) => a.username.localeCompare(b.username)
const ROLE: Record<string, string> = { owner: 'Owner · always', admin: 'Admin · always' }
const YOU = 'You · always'

/** The ids that always can: the owners and admins, and the viewer (the server keeps them). */
export function fixedIds(access: ConnectionAccess, meId: number | null): Set<number> {
  const ids = new Set(access.always.map(a => a.user_id))
  if (meId !== null) ids.add(meId)
  return ids
}

/** What the dialog opens on: the saved choice and the saved people who could be unticked. */
export function draftOf(access: ConnectionAccess, meId: number | null): Draft {
  const fixed = fixedIds(access, meId)
  return {
    choice: access.access,
    ticked: access.members.map(m => m.user_id).filter(id => !fixed.has(id)),
    agents: access.agents.map(a => a.agent_id),
  }
}

/**
 * The dialog's list, in order: the viewer, the owners and admins, the people it was given to
 * when it opened (a suspended one among them, badged), then the rest of the team. Ticking
 * moves nobody. A search hides only active people who could be ticked. `roster` null is a
 * team list that failed: the people already given it still show.
 */
export function peopleRows(
  access: ConnectionAccess, roster: Candidate[] | null, meId: number | null, ticked: number[], query = '',
): People {
  const on = new Set(ticked)
  const fixed = fixedIds(access, meId)
  const saved = new Set(access.members.map(m => m.user_id))
  const known = new Map<number, Candidate>()
  for (const m of access.members) known.set(m.user_id, m)
  for (const m of roster ?? []) known.set(m.user_id, m)

  const always: PersonRow[] = [...access.always].sort(byName).map(a => ({
    userId: a.user_id, name: a.username, email: a.email, checked: true, fixed: true, suspended: false,
    badge: a.user_id === meId ? YOU : ROLE[a.role] ?? ROLE.admin,
  }))
  const me = meId !== null && !access.always.some(a => a.user_id === meId) ? known.get(meId) : undefined
  const mine: PersonRow[] = me
    ? [{ userId: me.user_id, name: me.username, email: me.email, checked: true, fixed: true, suspended: false, badge: YOU }]
    : []
  const first = [...mine, ...always].sort((a, b) => Number(b.userId === meId) - Number(a.userId === meId))

  // Someone no longer active stays only while it is still given to them.
  const pickable = [...known.values()]
    .filter(m => !fixed.has(m.user_id) && (m.status === 'active' || saved.has(m.user_id))).sort(byName)
  const active = pickable.filter(m => m.status === 'active')
  const q = query.trim().toLowerCase()
  const hit = (m: Candidate) => !q || m.status !== 'active'
    || m.username.toLowerCase().includes(q) || m.email.toLowerCase().includes(q)
  const pick = (m: Candidate): PersonRow => ({
    userId: m.user_id, name: m.username, email: m.email, checked: on.has(m.user_id), fixed: false,
    suspended: m.status !== 'active', badge: m.status !== 'active' ? 'Suspended' : '',
  })
  const shown = pickable.filter(hit)

  return {
    rows: [...first, ...shown.filter(m => saved.has(m.user_id)).map(pick), ...shown.filter(m => !saved.has(m.user_id)).map(pick)],
    pickable: pickable.length,
    noMatch: q !== '' && active.length > 0 && !shown.some(m => m.status === 'active'),
  }
}

/** The ticks that still name someone the list can show: a person who left since is dropped,
 *  so a save never sends them again. Unchanged while the team list is not known. */
export function stillPickable(
  access: ConnectionAccess, roster: Candidate[] | null, meId: number | null, ticked: number[],
): number[] {
  if (roster === null) return ticked
  const shown = new Set(peopleRows(access, roster, meId, ticked).rows.map(r => r.userId))
  const kept = ticked.filter(id => shown.has(id))
  return kept.length === ticked.length ? ticked : kept
}

/** The id of a row's Share button: where focus returns when its dialog closes. */
export const shareButtonId = (connId: number) => `connection-${connId}-share`

/** The footer's line. Counts who can use it once saved: a suspended person cannot. */
export function summaryLine(choice: Choice, rows: PersonRow[], agents = 0): string {
  if (choice === 'everyone') return 'Everyone in the workspace can use this'
  const n = rows.filter(r => r.checked && !r.suspended).length
  if (!agents) return n >= 2 ? `${n} people can use this` : 'Only you can use this'
  return `${n >= 2 ? `${n} people` : 'You'} and ${agents === 1 ? '1 agent' : `${agents} agents`} can use this`
}

const sorted = (ids: number[]) => [...new Set(ids)].sort((a, b) => a - b)
const sameSet = (a: number[], b: number[]) => {
  const x = sorted(a), y = sorted(b)
  return x.length === y.length && x.every((id, i) => id === y[i])
}

/** Whether Save would change anything. */
export function changed(access: ConnectionAccess, draft: Draft, meId: number | null): boolean {
  if (draft.choice !== access.access) return true
  if (draft.choice === 'everyone') return false
  const saved = draftOf(access, meId)
  return !sameSet(saved.ticked, draft.ticked) || !sameSet(saved.agents, draft.agents)
}

/** `agent_ids` goes only when the agents changed: an agent kept from a deleted project is
 *  then never sent again for an unrelated change. */
export function bodyOf(draft: Draft, access: ConnectionAccess): ConnectionAccessIn {
  if (draft.choice === 'everyone') return { access: 'everyone' }
  const body: ConnectionAccessIn = { access: 'restricted', user_ids: sorted(draft.ticked) }
  if (!sameSet(draft.agents, access.agents.map(a => a.agent_id))) body.agent_ids = sorted(draft.agents)
  return body
}

/** An agent of the workspace, as the agents list gives it. */
export interface AgentCandidate {
  id: number
  name: string
}

export interface AgentItem {
  value: string
  label: string
  subtext?: string
  dimmed?: boolean
}

/**
 * The agents to pick from: the ones it is given to first, then the rest, each by name. An
 * agent whose project was deleted shows only while still picked, drawn back; once unticked it
 * is gone. `candidates` null (loading, or failed): only the ones it is given to.
 */
export function agentItems(access: ConnectionAccess, candidates: AgentCandidate[] | null, picked: number[]): AgentItem[] {
  const on = new Set(picked)
  const byLabel = (a: AgentItem, b: AgentItem) => a.label.localeCompare(b.label)
  const held = access.agents.filter(a => !a.project_deleted || on.has(a.agent_id))
  const heldIds = new Set(access.agents.map(a => a.agent_id))
  const first = held.map((a): AgentItem => a.project_deleted
    ? { value: String(a.agent_id), label: a.name, dimmed: true, subtext: COPY.agentGone }
    : { value: String(a.agent_id), label: a.name })
  const rest = (candidates ?? []).filter(c => !heldIds.has(c.id)).map((c): AgentItem => ({ value: String(c.id), label: c.name }))
  return [...first.sort(byLabel), ...rest.sort(byLabel)]
}
