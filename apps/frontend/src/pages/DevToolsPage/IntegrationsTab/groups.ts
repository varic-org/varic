// WHICH GROUP A CONNECTED ROW SITS UNDER — Used by varic / Sources / Databases — decided here,
// by rule, never by hand; and every word each group says: heading, one line, empty line,
// door.
//
// THIS IS THE ONE FILE THE INTEGRATIONS PAGE MAY SAY "MCP" IN, and `mcp_word.test.mjs`
// names it for exactly three strings: the Sources line, its empty line and its door. The
// old rule was overridden: without that word, browsing connections gives no way to tell
// which entry is an MCP server and which is a plain connection. A person deciding what to
// add is looking for that word, and a page that hides it is the confusion, not the cure.
// It still
// never reaches a row sentence or a status: those live in `credentialState/verdict.ts` and
// `ConnectionRow.tsx`, which stay on the test's forbidden list.
//
// A REACT-FREE LEAF. The grouping is invisible when it is wrong — a by-address row filed
// under Databases still renders a perfectly good row — so it is a plain function
// `connection_groups.test.mjs` executes.
//
// Run: npm test -w apps/frontend  (test/connection_groups.test.mjs)
import type { Connection } from '../../../services/connectionTypes'
import type { CatalogEngine } from '../../../services/integrationsCatalogTypes'
import { hasAddress } from '../../../utils/isSource'
import { CATALOG_BY_ID, markIdOf } from './catalog'

export type Group = 'varic' | 'sources' | 'data'

export const GROUP_ORDER: Group[] = ['varic', 'sources', 'data']

export interface GroupCopy {
  heading: string
  /** The one line under the heading. */
  line: string
  /** The one line a group with no rows shows. Empty for Used by varic — its fixed slots are
   *  always there, and an empty slot already reads "Not connected". */
  empty: string
  /** The group's door. Empty for Used by varic — each slot is its own door. */
  door: string
  /** A second way in beside the door, or ''. Sources has one: the same form, reached
   * through the list of servers the engine's registry serves rather than by a pasted
   * address. It is drawn as a LINK, not a second button — two outline buttons side by
   * side read as two equal choices, and the door is the one that always works. */
  browse: string
  /** The word between the door and the second way in, or ''. Its own field because every
   *  word on that screen comes from this file. */
  joiner: string
}

export const GROUP_COPY: Record<Group, GroupCopy> = {
  varic: {
    heading: 'Used by varic',
    line: 'What varic acts with on your behalf.',
    empty: '',
    door: '',
    browse: '',
    joiner: '',
  },
  sources: {
    heading: 'Sources',
    line: 'MCP servers a step can ask while it runs.',
    empty: 'No MCP servers yet.',
    door: 'Add MCP server',
    browse: 'Browse connections',
    joiner: 'or',
  },
  data: {
    heading: 'Databases',
    line: 'Databases a step can query.',
    empty: 'No databases yet.',
    door: 'Add database',
    browse: '',
    joiner: '',
  },
}

/** What a group offers under its rows: its door (both of them, where it has two), or
 *  nothing. */
export type DoorState = 'door' | 'none'

/**
 * A DOOR RENDERS ONLY WHERE THE EXECUTING PLANE CAN USE WHAT IT ADDS. Keyed on the
 * PROJECT's `execution_mode`, never on the plane the page is served from — the desktop
 * proxies cloud projects, and a cloud project opened there runs its queries in the cloud.
 *
 * Both doors are on both planes: a source is read through the one owned MCP client, and a
 * database through the one executor (`services/integrations/database`, wired by `run_builder.py` in the
 * cloud and `workflow_nodes_database.py` on the desktop — 2026-09-18). The mode still gates
 * the doors because a door that opens before the project has answered would promise a row
 * to a plane the page does not know yet: nothing is offered while the mode is `''`. A plane
 * that loses an executor gets its `'none'` here, by mode, never by hiding the group.
 */
export function doorsFor(mode: string): Record<Group, DoorState> {
  return {
    varic: 'none',
    sources: mode ? 'door' : 'none',
    data: mode ? 'door' : 'none',
  }
}

/**
 * 1. An ADDRESS makes a source, whatever card the row came from — `hasAddress`, the address
 *    half of the predicate the node's picker reads (`isSource`). A server Varic RUNS for a
 *    row (MongoDB) is a source to the pickers but has no address: its card (`reads`) files
 *    it under Databases, where people look for it.
 * 2. Otherwise the CARD the row resolved to says what it is for: `acts` is what varic
 *    posts, pushes, pays or deploys with; `reads` is what a step reads.
 * 3. A row no card claims is Databases — a legacy row for a vendor that was cut, or a
 *    `database` row whose engine has no driver. It renders there as "Not supported", and
 *    Used by varic is a claim this screen must not make on a guess.
 *
 * NO ENGINES HERE. A database row with no address has exactly one group whatever its
 * engine says, so the answer never waits on the catalog's round trip.
 */
export function groupOf(row: Connection): Group {
  if (hasAddress(row)) return 'sources'
  const card = CATALOG_BY_ID[markIdOf(row.integration, row.public_config, null)]
  return card?.role === 'acts' ? 'varic' : 'data'
}

/**
 * Whether anything on this plane can SPEND the row — the difference between a row that
 * offers Check / Replace / Turn off and one that reads "Not supported — remove it".
 *
 * A url-bearing row is always supported: the owned client dials any address, and a preset
 * row carries the preset's id as its mark (`markIdOf`), which is not a card and must not be
 * looked up as one — read through the card table alone, a Sentry row was filed as a vendor
 * that had been cut. A database row is supported when the executing plane SERVES its
 * engine (`engines`, the catalog route's list — null until it answers, and until then the
 * row is taken at its word): `markIdOf` answers the bare `database` exactly when nothing
 * does. Read through the card table alone, a MySQL row read "Not supported" while its
 * queries ran. Every other row is supported exactly when a card claims it.
 */
export function isSupported(row: Connection, engines: CatalogEngine[] | null): boolean {
  if (hasAddress(row)) return true
  const id = markIdOf(row.integration, row.public_config, engines)
  return row.integration === 'database' ? id !== 'database' : Boolean(CATALOG_BY_ID[id])
}
