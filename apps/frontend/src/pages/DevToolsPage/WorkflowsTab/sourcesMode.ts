// The agent node's Sources field, decided without React: the stored cfg → a mode, a
// mode → the cfg Apply writes, and which connections are rows with which second line.
// A pure leaf so apps/frontend/test/source_picker.test.mjs can run it under node; the
// rendering half is SourcePicker.tsx.
//
// The stored form is the engines' (`credentials_core.sources.selected_ids` reads it on
// both planes): `use_project_sources: 'true'` is the on-bit exactly as before, and
// `sources_selected` is a JSON array of NUMERIC connection ids, present only in the
// only-these mode. Off and every-source DELETE the key, never store it empty.

import type { Connection as Conn } from '../../../services/connectionService'
// The resolver's own predicate (credentials_core/sources.py), shared with the Sources group
// in Integrations so the node's list and that group are one set — never a private copy.
import { canUse, isLimited, usable } from '../../../utils/connectionAccess'
import { isSource, sourceHost } from '../../../utils/isSource'
import { CHOSEN_ONLY, CLOSED_LINE } from './limited'

export type SourcesMode = 'off' | 'all' | 'selected'
export type ConnectionsStatus = 'loading' | 'ready' | 'failed'

export const USE_PROJECT_SOURCES = 'use_project_sources'
export const SOURCES_SELECTED = 'sources_selected'

export interface SourceRow {
  id: number
  name: string
  host: string
  /** The second line: the host, or the one sentence naming why the run will not reach it. */
  line2: string
  tone: 'muted' | 'warn'
  /** Turned off in Integrations — the row dims. */
  off: boolean
  /** Ticked on the node, but no connection carries that id any more. */
  removed: boolean
  /** Ticked on the node, and limited to people this editor is not one of: it stays ticked
   *  and cannot be changed here. */
  closed: boolean
}

const asList = (raw?: string): unknown[] | null => {
  try { const v = JSON.parse(raw || ''); return Array.isArray(v) ? v : null } catch { return null }
}

// The ids a stored list holds, read the way the engine reads it
// (`credentials_core.sources.selected_ids`): finite non-negative integers, numeric strings
// trimmed; bools, null, blanks, non-integers dropped; duplicates folded. Not `parseIds`
// (Skills), whose `Number` coercion turns `true` into 1 and `null` into 0.
const idsOf = (items: unknown[]): number[] => {
  const ids = new Set<number>()
  for (const x of items) {
    const n = typeof x === 'number' ? x : typeof x === 'string' && x.trim() ? Number(x.trim()) : NaN
    if (Number.isInteger(n) && n >= 0) ids.add(n)
  }
  return [...ids]
}

/** The mode a stored cfg opens as. 'selected' iff the key parses to a JSON array — the
 *  same test the engines apply — so a hand-written `'[]'` opens as only-these with
 *  nothing ticked (the engine offers nothing) rather than as every source. */
export function sourcesModeFrom(cfg?: Record<string, string>): { mode: SourcesMode; ids: number[] } {
  const on = String(cfg?.[USE_PROJECT_SOURCES] ?? '').toLowerCase() === 'true'
  const list = asList(cfg?.[SOURCES_SELECTED])
  const ids = list ? idsOf(list) : []
  if (!on) return { mode: 'off', ids }
  return { mode: list ? 'selected' : 'all', ids }
}

/** The count beside the label. Empty until the connections have actually ARRIVED — a
 *  "none connected" over the skeleton or beside the failed note would be a lie, and it is
 *  announced (aria-live). Ignores the filter: it reports the unfiltered truth. */
export function countMeta(mode: SourcesMode, status: ConnectionsStatus, rows: SourceRow[], ids: number[]): string {
  if (status !== 'ready' || mode === 'off') return ''
  if (mode === 'all') {
    const n = rows.filter(r => !r.removed && !r.closed).length
    return n ? `${n} connected` : 'none connected'
  }
  return `${ids.length} of ${rows.length} ticked`
}

/** Writes the mode into `cfg` in place. */
export function applySourcesMode(cfg: Record<string, string>, mode: SourcesMode, ids: number[]): void {
  delete cfg[SOURCES_SELECTED]
  cfg[USE_PROJECT_SOURCES] = mode === 'off' ? '' : 'true'
  if (mode === 'selected') cfg[SOURCES_SELECTED] = JSON.stringify(ids)
}

/** The rows the list shows: the source connections this person may use, by name; then the
 *  ticked ones limited to other people, kept and not changeable; then the ticked ids no
 *  connection carries any more — rendered ticked, so unticking is how they leave. */
export function sourceRows(connections: Conn[], ticked: number[]): SourceRow[] {
  const on = new Set(ticked)
  const open = usable(connections).filter(isSource).map((c): SourceRow => {
    const host = sourceHost(c)
    const off = c.enabled === false
    const bad = c.state === 'invalid' ? "Rejected in Integrations — won't be reached"
      : c.state === 'expired' ? "Grant expired — won't be reached" : ''
    const where = isLimited(c) ? [host, CHOSEN_ONLY].filter(Boolean).join(' · ') : host
    return {
      id: c.id, name: c.name, host, off, removed: false, closed: false,
      line2: off ? "Turned off in Integrations — won't be reached" : bad || where,
      tone: !off && bad ? 'warn' : 'muted',
    }
  }).sort((a, b) => a.name.localeCompare(b.name))
  // A closed row has no address left, so it is found by its tick, not by `isSource`.
  const closed = connections.filter(c => !canUse(c) && on.has(c.id)).map((c): SourceRow => ({
    id: c.id, name: c.name, host: '', off: false, removed: false, closed: true, line2: CLOSED_LINE, tone: 'muted',
  })).sort((a, b) => a.name.localeCompare(b.name))
  const rows = [...open, ...closed]
  const known = new Set(rows.map(r => r.id))
  const removed = [...new Set(ticked)].filter(id => !known.has(id)).sort((a, b) => a - b).map((id): SourceRow => ({
    id, name: `Source #${id}`, host: '', off: false, removed: true, closed: false,
    line2: 'Removed from Integrations — untick to drop it', tone: 'warn',
  }))
  return [...rows, ...removed]
}
