// What the builder's pickers say and offer when a connection is limited to chosen people. A
// step may keep one its editor cannot use; it is named, and never offered for a new pick.
// A leaf: no React (test/source_picker.test.mjs runs it).
import type { Connection as Conn } from '../../../services/connectionService'
import { canUse, isLimited, usable } from '../../../utils/connectionAccess'

export const CHOSEN_ONLY = 'Chosen people only'
export const CLOSED_LINE = "Limited to chosen people — you can't change it"

/** The databases this person may pick for a step. */
export function pickableDatabases(connections: Conn[]): Conn[] {
  return usable(connections).filter(c => c.integration === 'database')
}

/** The connection a step already points at, when this person may not use it; else null. */
export function closedPick(connections: Conn[], connId: string): Conn | null {
  return connections.find(c => String(c.id) === connId && !canUse(c)) ?? null
}

export const dbOptionLabel = (c: Conn) => (isLimited(c) ? `${c.name} · chosen people only` : c.name)
export const closedOptionLabel = (c: Conn) => `${c.name} — limited to chosen people`
export const closedDbHelp = (c: Conn) =>
  `${c.name} is limited to chosen people and you are not one of them. This step keeps it.`
const listOf = (raw?: string): unknown[] => {
  try { const v = JSON.parse(raw || ''); return Array.isArray(v) ? v : [] } catch { return [] }
}
const shutIds = (connections: Conn[]) => new Set(connections.filter(c => !canUse(c)).map(c => String(c.id)))

/** The connections a step's settings name that this person may not use. A step with one is
 *  not theirs to change: the server stores it as it was. */
export function closedOf(connections: Conn[], cfg: Record<string, string> | undefined): Conn[] {
  const named = new Set([String(cfg?.connection ?? ''), ...listOf(cfg?.sources_selected).map(String)])
  return connections.filter(c => !canUse(c) && named.has(String(c.id)))
}

/** A step's settings for a COPY of it: without the connections this person may not use, which
 *  a new step cannot be given. */
export function withoutClosed(connections: Conn[], cfg: Record<string, string>): Record<string, string> {
  const shut = shutIds(connections)
  const out = { ...cfg }
  if (shut.has(String(out.connection ?? ''))) out.connection = ''
  const ticked = listOf(out.sources_selected)
  const kept = ticked.filter(x => !shut.has(String(x)))
  if (kept.length !== ticked.length) out.sources_selected = JSON.stringify(kept)
  return out
}

/** At the top of a step this person may not change, naming why. */
export const heldStepHelp = (names: string[]) =>
  `${names.join(', ')} ${names.length === 1 ? 'is' : 'are'} limited to chosen people and you are not one of them. You can't change this step.`
/** Under the Sources modes, when a ticked source holds the step to "Use only these". */
export const heldHelp = (names: string[]) =>
  `${names.join(', ')} ${names.length === 1 ? 'is' : 'are'} limited to chosen people and you are not one of them. This step keeps ${names.length === 1 ? 'it' : 'them'}.`
