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
//
// IN THE DESKTOP APP THERE CAN BE A FOURTH, AND IT IS NOT A CONNECTION OF THIS COMPUTER: the
// TEAM'S GitHub, connected on its Varic server and read through that server
// (`devtools/team_github.py`). The backend offers it only when this computer has no GitHub of
// its own switched on (`github_for`), so the same rule decides the row here.
//
// AND THE TEAM'S DATABASES, queried through that server the same way
// (`devtools/team_databases.py`): one row each, ON by default like every database. A
// connection of this computer with the same name wins (`team_databases.rows`), so its team
// twin is not listed.

import type { Connection } from '../../../services/connectionTypes'
import type { ChatProjectRow } from '../../../services/devtoolsService/chatTypes'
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
  /** A project's pill, as the Projects page shows it (`ExecutionModeBadge`). */
  mode?: 'cloud' | 'local'
  /** The row's logo (a `VendorMark` id), as Integrations picks it (`catalog.markIdOf`). */
  mark?: string
  /** A project whose box is offline: listed, greyed, never ticked. */
  offline?: boolean
  /** A GitHub account (this computer's, or the team's): listed LAST, and OFF until ticked. */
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

/** The team's GitHub as the desktop's backend lists it (`GET /this-computer/` `team.github`):
 *  `id` is what a tick sends, never a connection id of this computer. */
export interface TeamGithub { id: string; name: string; usable: boolean }
/** An id of the team's (`team_github.offered`), never a connection of this computer. */
const TEAM_ID = /^team-/

/** A team database as the desktop's backend lists it (`GET /this-computer/` `team.databases`). */
export interface TeamDatabase { id: string; name: string; engine: string }

/** The line under a team database: whose it is, and where the query runs. */
export const teamDatabaseLine = (workspace: string) => `${workspace}’s database · queried on your Varic server`

/** The team's databases, minus any whose name a connection of this computer already has. */
function teamDatabaseRows(connections: Connection[], dbs: TeamDatabase[], workspace = ''): ChatSource[] {
  const taken = new Set(connections.map(c => c.name.toLowerCase()))
  return dbs
    .filter(d => !taken.has(d.name.toLowerCase()))
    .map(d => ({ id: d.id, name: d.name, host: teamDatabaseLine(workspace || 'Your team'), mark: (d.engine || 'database').toLowerCase() }))
}

/** The line under the team's GitHub: whose it is, and what a tick lets chat read. */
export const teamGithubLine = (workspace: string) =>
  `${workspace}’s GitHub · the repositories it can read`

/** The team's row, or none: this computer's own GitHub, switched on, is the one chat reads
 *  with, and a team account GitHub refused reads nothing. */
function teamRow(connections: Connection[], team?: TeamGithub | null, workspace = ''): ChatSource[] {
  if (!team || !team.usable || connections.some(c => c.integration === 'github' && c.enabled)) return []
  return [{ id: team.id, name: team.name, host: teamGithubLine(workspace || 'Your team'), github: true, mark: 'github' }]
}

/** The connection rows the picker offers: the integrations by name, then GitHub last. */
export function chatSources(
  connections: Connection[], team?: TeamGithub | null, workspace?: string, teamDbs: TeamDatabase[] = [],
): ChatSource[] {
  return connections
    .filter(c => isDatabase(c) || isGithub(c) || (isSource(c) && DIALABLE.includes(transportOf(c))))
    .map((c): ChatSource => ({ id: String(c.id), name: c.name, host: lineOf(c), mark: markOf(c), ...(isGithub(c) && { github: true }) }))
    .concat(teamRow(connections, team, workspace))
    .concat(teamDatabaseRows(connections, teamDbs, workspace))
    .sort((a, b) => Number(!!a.github) - Number(!!b.github) || a.name.localeCompare(b.name))
}

/** The id a tick on another project sends (`chat_projects.PREFIX`). */
export const PROJECT_ID = /^project-/

/** The line under a project row: its repository, read from Varic's own checkout. */
export const projectLine = (repo: string) => (repo ? `${repo} · read directly, no GitHub` : 'Read directly, no GitHub')

/** What an offline project's row says instead of its repository. */
export const OFFLINE_LINE = 'Its box is offline — its code can’t be read right now'

/** The workspace's projects as rows -- this computer's and, on the desktop, the team's cloud
 *  ones -- by name. They come FIRST in the picker. */
export function projectSources(rows: ChatProjectRow[]): ChatSource[] {
  return rows
    .map(r => ({
      id: r.id, name: r.name, project: true, mode: r.mode ?? 'cloud',
      ...(r.online === false ? { offline: true, host: OFFLINE_LINE } : { host: projectLine(r.repo) }),
    }))
    .sort((a, b) => a.name.localeCompare(b.name))
}

/** What is ticked when the conversation has said nothing -- the server's own reading of a send
 *  with no `sources` (`chat_projects.split`, `chat_sources.github_for`): every project whose
 *  box is online and every connection, except GitHub (the owner's call, 2026-12-09). */
export function defaultSelection(
  connections: Connection[], team?: TeamGithub | null, projects: ChatProjectRow[] = [],
  teamDbs: TeamDatabase[] = [],
): string[] {
  return [
    ...projectSources(projects).filter(s => !s.offline).map(s => s.id),
    ...chatSources(connections, team, '', teamDbs).filter(s => !s.github).map(s => s.id),
  ]
}

/** A stored selection, minus the ids that are no longer rows — a connection deleted in
 *  Integrations, a database switched off while ticked. The server answers a foreign id
 *  with a 400 and the picker has no row to untick, so a ghost would block every send.
 *  `listed` null means the list is not known (loading, or the request failed): nothing is
 *  dropped then, because a turn must not lose its narrowing to a failed request. The same
 *  holds for the team's half alone (`teamKnown` false): its id stays until the team answers,
 *  and for the projects' (`projectsKnown` false). */
export function listedOnly(
  ids: string[] | null, listed: ChatSource[] | null, teamKnown = true, projectsKnown = true,
): string[] | null {
  if (!ids || !listed) return ids
  const have = new Set(listed.map(s => s.id))
  return ids.filter(id =>
    have.has(id) || (!teamKnown && TEAM_ID.test(id)) || (!projectsKnown && PROJECT_ID.test(id)))
}
