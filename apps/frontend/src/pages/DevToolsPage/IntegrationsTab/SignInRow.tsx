// A connection someone signs in to on the vendor's own page. The same line as every other row
// (`RowLine`); what it SAYS comes from the server's sign-in status, not from a stamp.
//
// While the browser is away the row is the waiting surface — there is no separate dialog —
// and its sentence is a live region, so the outcome is heard as well as toasted.
import { useEffect, useRef, useState } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import { ExternalLink } from '@varic/ui/icons'
import type { Connection } from '../../../services/connectionTypes'
import type { CatalogPreset } from '../../../services/integrationsCatalogTypes'
import { markIdOf, typeLabelOf } from './catalog'
import { isEnabled, rowVerdict } from './credentialState'
import { RowMenu } from './ConnectionRow'
import { RowLine } from './RowLine'
import { signInVerdict, waitingLane } from './signIn'
import type { Who } from './access'
import { ShareButton } from './ShareButton'
import { useSignInRow } from './useSignIn'

export interface SignInRowProps {
  row: Connection
  /** A caption under the row while it is signed in ('' = none). */
  note?: string
  /** The catalog's presets, null until it answers: a row's vendor is its preset's name. */
  presets: CatalogPreset[] | null
  busy: boolean
  now: number
  /** The row a Connect just made: focus lands on its Cancel. */
  started: boolean
  onRemove: () => void
  onSetEnabled: (enabled: boolean) => void
  /** "Use a token": the vendor refused this server's address. */
  onUseToken: () => void
  onChanged: () => void
  /** Who may use it, as a pill on the title line (absent = say nothing). */
  who?: Who | null
  /** Open "Who can use this". Passed only where this person decides. */
  onAccess?: () => void
}

type Confirm = 'disconnect' | 'remove' | null

export function SignInRow({ row, note, presets, busy: rowBusy, now, started, onRemove, onSetEnabled, onUseToken, onChanged, who, onAccess }: SignInRowProps) {
  const { status, shown, vendor, busy: signBusy, connect, cancel, disconnect, settledLoud } = useSignInRow(row, presets, onChanged)
  const [confirm, setConfirm] = useState<Confirm>(null)
  const busy = rowBusy || signBusy
  const enabled = isEnabled(row)
  const verdict = signInVerdict(shown, status, vendor, row.name, now)
  const off = enabled ? null : rowVerdict({ state: 'stored', enabled: false })
  const action = enabled ? verdict.action : null
  const group = useRef<HTMLDivElement>(null)
  const cancelButton = useRef<HTMLButtonElement>(null)
  const focused = new URLSearchParams(window.location.search).get('conn') === String(row.id)

  useEffect(() => { if (started && shown === 'waiting') cancelButton.current?.focus() }, [started, shown])
  useEffect(() => { if (settledLoud) group.current?.focus() }, [settledLoud])

  const run = () => {
    if (!action) return
    if (action.kind === 'cancel') void cancel()
    else if (action.kind === 'token') onUseToken()
    else void connect()
  }
  const signedIn = shown === 'connected' || shown === 'expired' || shown === 'left'

  return (
    <Box ref={group} tabIndex={-1} aria-label={row.name} _focusVisible={{ outline: 'none' }}>
      <RowLine
        markId={markIdOf(row.integration, row.public_config, null)}
        tone={off ? 'muted' : verdict.tone}
        title={row.name}
        type={typeLabelOf(row.integration, row.public_config, null)}
        who={who}
        sentence={off ? off.sentence : verdict.sentence}
        sentenceColor={off ? off.color : verdict.color}
        dimmed={Boolean(off)}
        focused={focused}
        live
        actions={(
          <>
            {off && (
              <Button variant="outline" size="sm" disabled={busy} onClick={() => onSetEnabled(true)}>Turn on</Button>
            )}
            {action && (
              <Button ref={action.kind === 'cancel' ? cancelButton : undefined}
                variant="outline" size="sm" onClick={run} disabled={busy} aria-label={action.ariaLabel}>
                {action.label}
                {action.kind !== 'cancel' && action.kind !== 'token' && (
                  <Box as="span" lineHeight="0" aria-hidden="true"><ExternalLink size={12} /></Box>
                )}
              </Button>
            )}
            {onAccess && <ShareButton connId={row.id} name={row.name} busy={busy} onClick={onAccess} />}
            <RowMenu name={row.name} busy={busy} canCheck={false} canReplace={enabled && signedIn}
              editLabel="Reconnect" enabled={enabled}
              onCheck={() => undefined} onEdit={() => { void connect() }}
              onDisconnect={signedIn ? () => setConfirm('disconnect') : undefined}
              onSetEnabled={onSetEnabled} onRemove={() => setConfirm('remove')} />
          </>
        )}
      >
        {note && shown === 'connected' && enabled && (
          <Text textStyle="caption" color="fg.muted" mt="6px" pl="44px">{note}</Text>
        )}
        {shown === 'waiting' && enabled && (
          <Text textStyle="caption" color="fg.muted" mt="6px" pl="44px">{waitingLane(vendor)}</Text>
        )}
        {confirm && (
          <Box mt="10px">
            <Text textStyle="caption" color="fg.default">
              {confirm === 'disconnect'
                ? `Disconnect ${row.name}? Varic signs out of ${vendor} and steps stop using it. It stays in this list so anyone can connect it again.`
                : `Remove ${row.name}? Varic signs out of ${vendor} and deletes this connection.`}
            </Text>
            <Flex gap="8px" mt="8px">
              <Button variant="danger" size="sm" loading={busy} disabled={busy}
                aria-label={confirm === 'disconnect' ? `Disconnect ${row.name}` : undefined}
                onClick={() => { setConfirm(null); if (confirm === 'disconnect') void disconnect(); else onRemove() }}>
                {confirm === 'disconnect' ? `Disconnect ${row.name}` : `Remove ${row.name}`}
              </Button>
              {confirm === 'remove' && signedIn && (
                <Button variant="outline" size="sm" disabled={busy}
                  onClick={() => { setConfirm(null); void disconnect() }}>
                  Disconnect instead
                </Button>
              )}
              <Button variant="ghost" size="sm" disabled={busy} onClick={() => setConfirm(null)}>Cancel</Button>
            </Flex>
          </Box>
        )}
      </RowLine>
    </Box>
  )
}
