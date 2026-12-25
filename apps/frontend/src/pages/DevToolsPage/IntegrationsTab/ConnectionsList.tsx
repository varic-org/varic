// ONE GROUP'S ROWS — the bordered container, and the rejected rows promoted above it.
//
// Split out of the tab shell, which sat at the 500-line wall with no baseline entry to grow
// into. A pure move: the shell still owns every piece of state and every handler, and hands
// this the rows plus what to do about them. Nothing here fetches, and nothing here decides
// what a row is — `recordState` is the one classifier and it reads the SERVED state.
//
// NO HEADING, NO SCOPE LINE, NO EMPTY LINE, NO BUTTON. Those are the group shell's
// (`ConnectionGroups.tsx`), which draws this once per group under its own heading; a list
// that carried its own heading would say "Connections" three times.
import { Box } from '@varic/ui'
import type { Connection } from '../../../services/connectionTypes'
import type { CatalogEngine, CatalogPreset, CatalogTracker } from '../../../services/integrationsCatalogTypes'
import { canUse } from '../../../utils/connectionAccess'
import { whoOf } from './access'
import { TRACKS_ISSUES, tracksIssues } from './catalog'
import { ClosedRow } from './ClosedRow'
import { isEnabled, recordState } from './credentialState'
import { ConnectionRow } from './ConnectionRow'
import { SignInRow } from './SignInRow'
import { isSignInRow } from './signIn'

/** What to do about a row, and which row is busy — one object, handed to every group. */
export interface RowHandlers {
  /** The database engines the executing plane serves, null until the catalog answers.
   *  Fetched once by the shell and handed to every row with the handlers. */
  engines: CatalogEngine[] | null
  /** The catalog's presets, the same fetch: a signed-in row names its vendor from them. */
  presets: CatalogPreset[] | null
  /** The catalog's trackers: a row one works through says it reads and creates issues. */
  trackers: CatalogTracker[] | null
  /** The row a check is in flight for, and the row a write is in flight for. */
  checkingId: number | null
  busyId: number | null
  now: number
  onCheck: (row: Connection) => void
  onEdit: (row: Connection) => void
  onRemove: (row: Connection) => void
  onSetEnabled: (row: Connection, enabled: boolean) => void
  /** The row a sign-in was just started for, and what a signed-in row's remedies need. */
  startedId: number | null
  onUseToken: (row: Connection) => void
  onChanged: () => void
  /** Open "Who can use this" for a row. Present only where connections can be limited to
   *  chosen people (a Cloud workspace): without it no row says or shows anything of it. */
  onAccess?: (row: Connection) => void
}

export interface ConnectionsListProps extends RowHandlers {
  rows: Connection[]
}

/** One row, wired. Shared with `IdentitySection`, which draws the acts rows after its two
 *  fixed slots — the same line, the same handlers, written once. */
export function connectionRow(c: Connection, h: RowHandlers) {
  // Before the sign-in branch: a closed row has no status to ask for.
  if (h.onAccess && !canUse(c)) return <ClosedRow key={c.id} row={c} />
  const note = tracksIssues(c.public_config.preset, h.trackers) ? TRACKS_ISSUES : ''
  const who = h.onAccess ? whoOf(c) : null
  const onAccess = h.onAccess && c.can_manage_access ? () => h.onAccess?.(c) : undefined
  if (isSignInRow(c)) {
    return (
      <SignInRow key={c.id} row={c} note={note} who={who} onAccess={onAccess} presets={h.presets} busy={h.busyId === c.id} now={h.now} started={h.startedId === c.id}
        onRemove={() => h.onRemove(c)} onSetEnabled={(enabled) => h.onSetEnabled(c, enabled)}
        onUseToken={() => h.onUseToken(c)} onChanged={h.onChanged} />
    )
  }
  return (
    <ConnectionRow
      key={c.id}
      row={c}
      note={note}
      engines={h.engines}
      state={recordState(c)}
      checking={h.checkingId === c.id}
      busy={h.busyId === c.id}
      now={h.now}
      onCheck={() => h.onCheck(c)}
      onEdit={() => h.onEdit(c)}
      onRemove={() => h.onRemove(c)}
      onSetEnabled={(enabled) => h.onSetEnabled(c, enabled)}
      who={who}
      onAccess={onAccess}
    />
  )
}

export function ConnectionsList({ rows, ...h }: ConnectionsListProps) {
  // A TURNED-OFF ROW IS NEVER PROMOTED, whatever the vendor last said about it. Nothing is
  // spending it, so a rejection on it is an alarm about something that cannot happen — and
  // the screen has exactly one alarm to spend.
  const alarming = (c: Connection) => canUse(c) && isEnabled(c) && recordState(c) === 'invalid'
  // By name, the order the node's Sources picker uses — so the group and the node's list
  // read the same top to bottom.
  const sorted = [...rows].sort((a, b) => a.name.localeCompare(b.name))
  const rejected = sorted.filter(alarming)
  const settled = sorted.filter(c => !alarming(c))

  return (
    <>
      {/* A rejected row is the one thing on this screen worth interrupting for, so it
          leaves the shared container and sits on its own tinted ground above it. */}
      {rejected.map(c => (
        <Box key={c.id} mb="10px" borderRadius="10px" overflow="hidden" bg="danger.subtle">
          {connectionRow(c, h)}
        </Box>
      ))}
      {settled.length > 0 && (
        <Box border="1px solid" borderColor="border.default" borderRadius="10px" overflow="hidden">
          {settled.map((c, i) => (
            <Box key={c.id} borderTop={i ? '1px solid' : undefined} borderTopColor="border.subtle">
              {connectionRow(c, h)}
            </Box>
          ))}
        </Box>
      )}
    </>
  )
}
