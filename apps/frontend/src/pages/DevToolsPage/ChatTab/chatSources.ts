// Which of a project's connections a chat turn may consult, and what is ticked when
// nobody has chosen. A REACT-FREE LEAF — the shape `sourcesMode.ts` has for the agent
// node's picker: both answers are decidable without a DOM, so they are decided here and
// only rendered by `SourcesPicker.tsx`. The copy never names the protocol
// (test/mcp_word.test.mjs).
//
// TWO KINDS OF ROW, AND BOTH PREDICATES ARE THE ENGINE'S. A SOURCE passes `isSource`, the
// shared address rule (`credentials_core/sources.py` keeps only url-bearing rows, and the
// node's picker and the Sources group in Integrations read it through that same function),
// on a transport in `DIALABLE`. A DATABASE is `integration === 'database'` and still
// switched on — `integrations/database/chat_tool.py` `databases`, the rows `query_database`
// may reach. One selection narrows both on the send. A row failing both is one no turn
// could consult, so offering it would be a tick that quietly does nothing.

import type { Connection } from '../../../services/connectionTypes'
import { isSource } from '../../../utils/isSource'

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
}

function hostOf(url: string): string {
  try { return new URL(url).host || url } catch { return url }
}

function transportOf(c: Connection): string {
  return String(c.public_config?.transport ?? '').trim().toLowerCase() || 'http'
}

/** A database a chat turn may query. The integration is the whole test — an HTTP source
 *  carries a host too — and a row turned off in Integrations is one the tool never offers. */
function isDatabase(c: Connection): boolean {
  return c.integration === 'database' && c.enabled
}

/** The rows the picker offers, by name. */
export function chatSources(connections: Connection[]): ChatSource[] {
  return connections
    .filter(c => isDatabase(c) || (isSource(c) && DIALABLE.includes(transportOf(c))))
    .map(c => ({
      id: String(c.id),
      name: c.name,
      host: isDatabase(c) ? String(c.public_config?.host ?? '').trim() : hostOf(String(c.public_config.url).trim()),
    }))
    .sort((a, b) => a.name.localeCompare(b.name))
}

/** What is ticked when the conversation has said nothing: every row offered. */
export function defaultSelection(connections: Connection[]): string[] {
  return chatSources(connections).map(s => s.id)
}

/** A stored selection, minus the ids that are no longer rows — a connection deleted in
 *  Integrations, a database switched off while ticked. The server answers a foreign id
 *  with a 400 and the picker has no row to untick, so a ghost would block every send.
 *  `listed` null means the list is not known (loading, or the request failed): nothing is
 *  dropped then, because a turn must not lose its narrowing to a failed request. */
export function listedOnly(ids: string[] | null, listed: ChatSource[] | null): string[] | null {
  if (!ids || !listed) return ids
  const have = new Set(listed.map(s => s.id))
  return ids.filter(id => have.has(id))
}
