import { useEffect, useRef } from 'react'
import { Box, Link, Text } from '@varic/ui'
import type { TicketRow } from '../../../services/devtoolsService'
import { DeliveryActions, FailureCause } from './DeliveryFailureSummary'
import { RenameDeliveryEditor } from './RenameDeliveryEditor'
import { ServerMessage } from './ServerMessage'
import { RECONNECT, RECONNECT_HREF, failureFace, failureHints, startingName } from './deliveryFailure'

interface Props {
  ticket: TicketRow
  projectId: number
  /** The Workstream's branch now, and whether it is one the person chose. */
  ownBranch: string
  userOwned: boolean
  /** Undelivered tickets in this Workstream: they go out as one pull request. */
  undelivered: number
  busy: boolean
  delivering: boolean
  editorOpen: boolean
  onEditorOpenChange: (open: boolean) => void
  onRetry: (id: string) => void
  onSent: (name: string, pattern: string | null) => void
  /** The live line: sent, delivered, refused again. */
  liveLine: string
}

/** "Not delivered", first in the side panel: GitHub's words, and the way out. */
export function DeliveryFailureSection({
  ticket, projectId, ownBranch, userOwned, undelivered, busy, delivering,
  editorOpen, onEditorOpenChange, onRetry, onSent, liveLine,
}: Props) {
  const face = failureFace(ticket, ownBranch, !userOwned)
  const renameRef = useRef<HTMLButtonElement | null>(null)
  const wasOpen = useRef(editorOpen)
  // Closing the editor hands focus back to the button that opens it.
  useEffect(() => {
    if (wasOpen.current && !editorOpen) renameRef.current?.focus()
    wasOpen.current = editorOpen
  }, [editorOpen])

  const text = face.showsText ? ticket.delivery_server_text || '' : ''
  const hints = face.pushing ? [] : failureHints(ticket.delivery_failure_kind, undelivered)
  return (
    <Box bg="danger.subtle" borderRadius="8px" p="12px" border="1px solid" borderColor="danger.solid">
      <Text fontSize="11px" fontWeight={700} letterSpacing="0.09em" color="danger.solid" textTransform="uppercase" mb="8px">
        Not delivered
      </Text>
      <FailureCause face={face} textStyle="bodySmall" color="fg.default" />
      {text && <Box mt="8px"><ServerMessage caption="GitHub said:" text={text} /></Box>}
      {hints.map(h => (
        <Text key={h} textStyle="caption" color="fg.muted" mt="8px">
          {h}
          {h.startsWith('Reconnect') && <> <Link href={RECONNECT_HREF} color="accent.solid">{RECONNECT}</Link></>}
        </Text>
      ))}
      {editorOpen && face.primary ? (
        <RenameDeliveryEditor
          ticketId={ticket.id}
          projectId={projectId}
          startName={startingName(ticket, ownBranch)}
          onSent={(name, pattern) => { onEditorOpenChange(false); onSent(name, pattern) }}
          onCancel={() => onEditorOpenChange(false)}
        />
      ) : (
        <DeliveryActions
          face={face}
          busy={busy}
          delivering={delivering}
          onRename={() => onEditorOpenChange(true)}
          onRetry={() => onRetry(ticket.id)}
          renameRef={renameRef}
          mt="12px"
        />
      )}
      {/* While pushing, the cause line already shows this; the live line only speaks it. */}
      <Box aria-live="polite" mt={liveLine && !face.pushing ? '10px' : 0}>
        {liveLine && <Text textStyle="bodySmall" color="fg.default" srOnly={face.pushing}>{liveLine}</Text>}
      </Box>
    </Box>
  )
}
