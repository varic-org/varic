// Which of a project's connections a chat turn may consult, and what is ticked when
// nobody has chosen. A REACT-FREE LEAF — the shape `sourcesMode.ts` has for the agent
// node's picker: both answers are decidable without a DOM, so they are decided here and
// only rendered by `SourcesPicker.tsx`. The copy never names the protocol
// (test/mcp_word.test.mjs).
//
// TWO KINDS OF ROW, AND BOTH PREDICATES ARE THE ENGINE'S. A SOURCE passes `isSource`, the
// shared rule (`credentials_core/sources.py` `is_source`: an address, or a server Varic runs
// such as MongoDB; the node's picker reads it through that same function), on a transport in
// `DIALABLE` — a hosted row carries none, and reads as `http` like any blank one. A DATABASE is `integration === 'database'` and still
// switched on — `integrations/database/chat_tool.py` `databases`, the rows `query_database`
// may reach. THE CONNECTED GITHUB ACCOUNT is the third: `integration === 'github'`, switched
// on and not refused by GitHub — `devtools/chat_sources.py` `github_for`, which reads the
// repositories that account can see. One selection narrows all three on the send. A row
// failing every test is one no turn could consult, so offering it would be a tick that
// quietly does nothing.


import type { Connection } from '../../../services/connectionTypes'
import type { ChatProjectRow } from '../../../services/devtoolsService/chatTypes'
import { usable } from '../../../utils/connectionAccess'
import { isSource, sourceHost } from '../../../utils/isSource'

/** The transports the owned client dials — `credentials_core/sources.py` `DIALABLE`.
 *  A blank `transport` reads as `http` there, so it reads as `http` here. */
const DIALABLE = ['http', 'sse']

export interface ChatSource {
  /** The connection id, as a string — what rides the send. */
  id: string
  name: string
  /** The 11px line under the name: the HOST — of a source's address, or the one a database
   *  is reached at — which is what tells two rows apart and is what Integrations and the
   *  node's picker already show for a source. It was called `kind` and never held one. */
  host: string
  /** A Varic project whose code chat reads directly (`devtools/chat_projects.py`), rather
   *  than a connection. Listed FIRST under its own heading, and ON until unticked. */
  project?: boolean
  /** The row's logo (a `VendorMark` id), as Integrations picks it (`catalog.markIdOf`). */
  mark?: string
  /** A project whose box is offline: listed, greyed, never ticked. */
  offline?: boolean
  /** The GitHub account: listed LAST, and OFF until ticked. */
  github?: boolean
}

function transportOf(c: Connection): string {
  return String(c.public_config?.transport ?? '').trim().toLowerCase() || 'http'
}

/** A database a chat turn may query. The integration is the whole test — an HTTP source
 *  carries a host too — and a row turned off in Integrations is one the tool never offers. */
function isDatabase(c: Connection): boolean {
  return c.integration === 'database' && c.enabled
}

/** The line under the GitHub account's name: what a tick lets chat read. */
export const GITHUB_SOURCE_LINE = 'GitHub · the repositories this account can read'

/** The connected GitHub account chat reads repositories through. A grant GitHub has refused
 *  or ended (`credentials_core.state.USABLE` holds neither) reads nothing, so it is not offered. */
function isGithub(c: Connection): boolean {
  return c.integration === 'github' && c.enabled && c.state !== 'invalid' && c.state !== 'expired'
}

/** The logo a connection wears: the preset it was added from while it has an address, a
 *  database's engine, else its integration — `IntegrationsTab/catalog.markIdOf`'s rule. */
function markOf(c: Connection): string {
  const cfg = c.public_config ?? {}
  if (isDatabase(c)) return String(cfg.engine ?? 'database').toLowerCase()
  return typeof cfg.preset === 'string' && cfg.preset && cfg.url ? cfg.preset : c.integration
}

function lineOf(c: Connection): string {
  if (isGithub(c)) return GITHUB_SOURCE_LINE
  return isDatabase(c) ? String(c.public_config?.host ?? '').trim() : sourceHost(c)
}

/** The connection rows the picker offers: the integrations by name, then GitHub last. */
export function chatSources(connections: Connection[]): ChatSource[] {
  // Only what this person may use: a connection limited to other people is never offered.
  return usable(connections)
    .filter(c => isDatabase(c) || isGithub(c) || (isSource(c) && DIALABLE.includes(transportOf(c))))
    .map((c): ChatSource => ({ id: String(c.id), name: c.name, host: lineOf(c), mark: markOf(c), ...(isGithub(c) && { github: true }) }))
    .sort((a, b) => Number(!!a.github) - Number(!!b.github) || a.name.localeCompare(b.name))
}

/** The id a tick on another project sends (`chat_projects.PREFIX`). */
export const PROJECT_ID = /^project-/

/** The line under a project row: its repository, read from Varic's own checkout. */
export const projectLine = (repo: string) => (repo ? `${repo} · read directly, no GitHub` : 'Read directly, no GitHub')

/** What an offline project's row says instead of its repository. */
export const OFFLINE_LINE = 'Its box is offline — its code can’t be read right now'

/** The workspace's projects as rows, by name. They come FIRST in the picker. */
export function projectSources(rows: ChatProjectRow[]): ChatSource[] {
  return rows
    .map(r => ({
      id: r.id, name: r.name, project: true,
      ...(r.online === false ? { offline: true, host: OFFLINE_LINE } : { host: projectLine(r.repo) }),
    }))
    .sort((a, b) => a.name.localeCompare(b.name))
}

/** What is ticked when the conversation has said nothing -- the server's own reading of a send
 *  with no `sources` (`chat_projects.split`, `chat_sources.github_for`): every project whose
 *  box is online and every connection, except GitHub (the owner's call, 2026-12-09). */
export function defaultSelection(connections: Connection[], projects: ChatProjectRow[] = []): string[] {
  return [
    ...projectSources(projects).filter(s => !s.offline).map(s => s.id),
    ...chatSources(connections).filter(s => !s.github).map(s => s.id),
  ]
}

/** A stored selection, minus the ids that are no longer rows — a connection deleted in
 *  Integrations, a database switched off while ticked. The server answers a foreign id
 *  with a 400 and the picker has no row to untick, so a ghost would block every send.
 *  `listed` null means the list is not known (loading, or the request failed): nothing is
 *  dropped then, because a turn must not lose its narrowing to a failed request. The same
 *  holds for the projects' half alone (`projectsKnown` false). */
export function listedOnly(ids: string[] | null, listed: ChatSource[] | null, projectsKnown = true): string[] | null {
  if (!ids || !listed) return ids
  const have = new Set(listed.map(s => s.id))
  return ids.filter(id => have.has(id) || (!projectsKnown && PROJECT_ID.test(id)))
}

/** Whether a failed send's sentence is the server refusing a connection its sender may no
 *  longer use (`devtools/chat_sources.py` `CLOSED_SOURCE`); any other failure keeps its words. */
export const closedRefusal = (said: string): boolean => said.startsWith('You can no longer use ')

/** What a failed send says when a connection it named stopped being this person's to use
 *  while the chat was open: the ids sent that were rows `before` and are not `after`. ''
 *  when none was — the server's own sentence stands. */
export function refusedLine(sent: string[] | undefined, before: ChatSource[], after: ChatSource[]): string {
  const still = new Set(after.map(s => s.id))
  const names = before.filter(s => sent?.includes(s.id) && !still.has(s.id)).map(s => s.name)
  if (!names.length) return ''
  if (names.length === 1) return `You can no longer use ${names[0]}. It is unticked now — send again.`
  const listed = `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
  return `You can no longer use ${listed}. They are unticked now — send again.`
}
