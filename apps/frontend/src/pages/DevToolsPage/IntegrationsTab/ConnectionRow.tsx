// One connection this project has. A LINE, not a card — a healthy connection is quiet type
// on a hairline, and the only thing that breaks out of the shared container is a row the
// vendor has actually rejected.
//
// Replaces the per-type groups. There is no "Database" header with its own add button any
// more: adding lives in one place (Browse connections), so a section header per type was a
// heading over a list of one that mostly said its own name back.
//
// THE ROW SAYS A VERDICT, NOT A PROTOCOL. One sentence about whether it works, and when that
// sentence has exactly one obvious next action, the action is an inline button rather than a
// kebab item — a diagnosis whose fix is one click deep is the R314 defect. `rowVerdict` owns
// both, together, so the sentence and the button cannot disagree.
import { useState } from 'react'
import { Box, Button, Flex, Menu, MenuContent, MenuItem, MenuTrigger, Text } from '@varic/ui'
import { MoreHorizontal } from '@varic/ui/icons'
import type { Connection } from '../../../services/connectionTypes'
import type { CatalogEngine } from '../../../services/integrationsCatalogTypes'
import type { Who } from './access'
import { markIdOf, typeLabelOf } from './catalog'
import { isEnabled, markTone, rowVerdict, stampsOf } from './credentialState'
import type { ValidationState } from './credentialState'
import { isSupported } from './groups'
import { RowLine } from './RowLine'
import { ShareButton } from './ShareButton'

export interface ConnectionRowProps {
  row: Connection
  /** A caption under the row while it works ('' = none). */
  note?: string
  /** The database engines the executing plane serves, null until the catalog answers —
   *  what a database row's label, mark and "Not supported" are read from. */
  engines: CatalogEngine[] | null
  state: ValidationState
  checking: boolean
  busy: boolean
  now: number
  onCheck: () => void
  onEdit: () => void
  onRemove: () => void
  /** Turn this connection off, or back on. Turning off keeps everything; `onRemove`
   *  destroys the secret. */
  onSetEnabled: (enabled: boolean) => void
  /** Who may use it, as a pill on the title line (absent = say nothing). */
  who?: Who | null
  /** Open "Who can use this". Passed only where this person decides. */
  onAccess?: () => void
}

export function ConnectionRow({
  row, note, engines, state, checking, busy, now, onCheck, onEdit, onRemove, onSetEnabled, who, onAccess,
}: ConnectionRowProps) {
  const [confirming, setConfirming] = useState(false)
  const shown: ValidationState = checking ? 'checking' : state
  const { error, validatedAt } = stampsOf(row)
  const enabled = isEnabled(row)
  // A row saved for a vendor that was cut (or a database engine with no driver) still
  // renders — `Connection.integration` is an open string on both planes — but nothing can
  // spend it, so it says so and offers only Remove: a Replace would open a form that no
  // longer exists, a check would 400, and turning it off keeps a secret nothing reads.
  // ONE rule, in the leaf (`isSupported`): read off the card table alone, a url-bearing row
  // wearing a preset's mark was filed here as a vendor that had been cut — and a MySQL row
  // was, until the served engine list became the authority.
  const supported = isSupported(row, engines)
  const verdict = rowVerdict({ state: shown, enabled, unsupported: !supported, error, validatedAt, now })

  // ONE PLACE decides what a remedy does, so a row cannot offer `Reconnect` and run a check.
  const remedy = verdict.remedy
  const runRemedy = () => {
    if (!remedy) return
    if (remedy.action === 'enable') onSetEnabled(true)
    else if (remedy.action === 'reconnect') onEdit()
    else onCheck()
  }

  return (
    <RowLine
      markId={markIdOf(row.integration, row.public_config, engines)}
      // `markTone` greys only a refused or expired credential, so a rejected Slack never
      // renders in cheerful Slack purple.
      tone={markTone(shown)}
      title={row.name}
      type={typeLabelOf(row.integration, row.public_config, engines)}
      who={who}
      sentence={verdict.sentence}
      sentenceColor={verdict.color}
      dimmed={verdict.dimmed}
      actions={(
        <>
          {/* The screen's one fill goes to the one thing that is actually wrong. */}
          {state === 'invalid' && enabled && supported && (
            <Button variant="solid" size="sm" onClick={onEdit} disabled={busy}>Fix</Button>
          )}
          {/* NEVER `solid`. `soleSolidButton` guarantees one filled control per screen, and
              N rows each carrying one breaks that invariant N times over. */}
          {remedy && (
            <Button variant={remedy.variant} size="sm" onClick={runRemedy} disabled={busy}>
              {remedy.label}
            </Button>
          )}
          {/* `can_check` is SERVED. This row used to take the default `canCheck` — true —
              so `Check now` was offered on every connection, and on ~20 of the 23 catalog
              integrations it could only ever 400. `slotPolicy` answered the same question
              for the two identity slots and was never consulted here. */}
          {onAccess && <ShareButton connId={row.id} name={row.name} busy={busy} onClick={onAccess} />}
          <RowMenu name={row.name} busy={busy} canCheck={supported && row.can_check && enabled}
            canReplace={supported} enabled={enabled}
            onCheck={onCheck} onEdit={onEdit} onSetEnabled={supported ? onSetEnabled : undefined}
            onRemove={() => setConfirming(true)} />
        </>
      )}
    >
      {note && enabled && state !== 'invalid' && (
        <Text textStyle="caption" color="fg.muted" mt="6px" pl="44px">{note}</Text>
      )}
      {/* Not ceremony: this destroys a secret nobody has a copy of. And it is the one place
          the two actions stand side by side, which is where the difference between them is
          actually legible — turning off is offered HERE because here is where somebody has
          already decided they want this connection to stop being used. */}
      {confirming && (
        <Box mt="10px">
          <Text textStyle="caption" color="fg.default">
            Remove {row.name}? The secret is deleted — you would have to paste it again.
            Turning it off keeps everything.
          </Text>
          <Flex gap="8px" mt="8px">
            <Button variant="danger" size="sm" loading={busy} disabled={busy}
              onClick={() => { setConfirming(false); onRemove() }}>
              Remove {row.name}
            </Button>
            {enabled && supported && (
              <Button variant="outline" size="sm" disabled={busy}
                onClick={() => { setConfirming(false); onSetEnabled(false) }}>
                Turn off instead
              </Button>
            )}
            <Button variant="ghost" size="sm" disabled={busy}
              onClick={() => setConfirming(false)}>Cancel</Button>
          </Flex>
        </Box>
      )}
    </RowLine>
  )
}

/** The row's secondary actions. A kebab rather than three inline buttons, because a settled
 *  row should read as type on a hairline and a Remove is not something to trip over. */
export function RowMenu({
  name, busy, canCheck, canReplace = true, canRemove = true, editLabel = 'Replace', enabled, onCheck,
  onEdit, onSetEnabled, onDisconnect, onRemove,
}: {
  name: string
  busy: boolean
  /** REQUIRED, and it used to default to true — which is how the connections list came to
   *  offer a `Check now` that 400s. A default here is a wrong answer nothing reports. */
  canCheck: boolean
  /** False for a row no card claims: there is no form to replace it with. */
  canReplace?: boolean
  canRemove?: boolean
  /** What the edit item says. Claude's opens a dialog that does more than replace. */
  editLabel?: string
  /** Absent for the identity slots, which have no toggle: they are not a list, and there is
   *  no second GitHub to fall back to. */
  enabled?: boolean
  onCheck: () => void
  onEdit: () => void
  onSetEnabled?: (enabled: boolean) => void
  /** A signed-in row: sign out, keep the row. */
  onDisconnect?: () => void
  onRemove: () => void
}) {
  return (
    <Menu>
      <MenuTrigger asChild>
        <Button variant="ghost" size="sm" px="8px" color="fg.muted" disabled={busy}
          aria-label={`${name} actions`}>
          <MoreHorizontal size={14} />
        </Button>
      </MenuTrigger>
      <MenuContent>
        {/* No item that 400s: a row whose secret is externally held has nothing this
            endpoint can ask the vendor about, and no Remove here reaches it. */}
        {canCheck && <MenuItem value="check" onClick={onCheck}>Check now</MenuItem>}
        {canReplace && <MenuItem value="replace" onClick={onEdit}>{editLabel}</MenuItem>}
        {/* Turn OFF lives here; turn ON is the inline remedy, because a turned-off row has
            exactly one obvious next action and hiding it in a kebab is the same defect as
            hiding a Reconnect. */}
        {onDisconnect && <MenuItem value="disconnect" onClick={onDisconnect}>Disconnect</MenuItem>}
        {onSetEnabled && enabled && (
          <MenuItem value="disable" onClick={() => onSetEnabled(false)}>Turn off</MenuItem>
        )}
        {canRemove && <MenuItem value="remove" onClick={onRemove}>Remove</MenuItem>}
      </MenuContent>
    </Menu>
  )
}
