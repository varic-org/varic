// The one place Slack is managed (Integrations › Slack). Home: this page's kind and "Who does
// this?". Own: `OwnApp`'s guided steps.
import { useEffect, useState } from 'react'
import { Box, Button, Flex, Modal, ModalBody, ModalCloseButton, Text, toaster } from '@varic/ui'
import { Copy, Laptop } from '@varic/ui/icons'
import type { SlackScope } from '../../services/agentsTriggerService'
import type { SlackConnection, SlackKind } from '../../services/agentsTriggerTypes'
import { KINDS, SUB, adminSteps } from './model'
import type { Shown } from './model'
import { KindSection } from './KindSection'
import { OwnApp } from './OwnApp'
import { copyText, manifestText, startOAuth } from './parts'

export interface SlackDialogProps {
  open: boolean
  onClose: () => void
  scope: SlackScope
  shown: Shown[]
  /** One line under the kind: where the other kind lives. */
  note: string
  /** This backend's connection. */
  status: SlackConnection | null
  onChanged: (s: SlackConnection) => void
  /** Opened by a deep link to one kind: its setup, when it is not connected. */
  start?: SlackKind | null
}

export function SlackDialog({ open, onClose, scope, shown, note, status, onChanged, start }: SlackDialogProps) {
  const managed = shown.find(x => x.manage)!.kind
  const [own, setOwn] = useState<{ kind: SlackKind; reconnect: boolean } | null>(null)
  const [oauthWait, setOauthWait] = useState(false)
  const [oauthError, setOauthError] = useState('')
  const connected = (k: SlackKind) => k === managed && !!status?.connected

  useEffect(() => {
    if (!open) { setOwn(null); setOauthWait(false); setOauthError(''); return }
    // Seeded once per opening: a deep link to This computer, not yet connected, is its setup.
    if (start === 'computer' && managed === 'computer' && !status?.connected) setOwn({ kind: start, reconnect: false })
  }, [open])
  // Add to Slack finishes in the browser; the poll above sees the row land.
  useEffect(() => { if (oauthWait && status?.connected && status.via === 'varic') setOauthWait(false) }, [oauthWait, status])

  const addToSlack = async () => {
    setOauthError('')
    const failed = await startOAuth(scope)
    if (failed) setOauthError(failed)
    else { setOauthWait(true); toaster.create({ description: 'Slack opened in your browser' }) }
  }
  const done = (s: SlackConnection) => {
    onChanged(s); setOwn(null)
    if (s.connected) toaster.create({ description: `Slack connected · ${KINDS[managed].name} · ${s.listening ? 'Listening' : 'Connecting'}` })
    else toaster.create({ description: `${KINDS[managed].name} Slack connection removed` })
  }
  const setup = shown.find(x => x.manage && !connected(x.kind))
  const title = own ? 'Your own Slack app' : 'Slack'

  return <Modal open={open} onOpenChange={o => { if (!o) onClose() }} size="lg" aria-label={title}>
    <ModalBody>
      <Flex direction="column" gap="16px">
        <Flex align="center" justify="space-between"><Text as="h2" textStyle="h2">{title}</Text><ModalCloseButton /></Flex>
        {own ? <OwnApp kind={own.kind} scope={scope} reconnect={own.reconnect} onBack={() => setOwn(null)} onConnected={done} />
          : <>
            <Text fontSize="13.5px" color="fg.muted">{SUB}</Text>
            <Text fontSize="12px" color="fg.muted">
              Slack reads use channels:history, groups:history, im:history, mpim:history, channels:read,
              groups:read, im:read, mpim:read, files:read and users:read. Search requires optional user consent for search:read.
            </Text>
            {!!status?.missing_read_scopes?.length && <Text role="status" fontSize="13px">
              Slack permissions missing: {status.missing_read_scopes.join(', ')}. Update your app manifest if you use
              your own app, reinstall the app in Slack, then reconnect it here.
            </Text>}
            {!!status?.read_errors?.length && <Box role="status" fontSize="13px">
              <Text>Slack refused some reads recently:</Text>
              {status.read_errors.map(e => <Text key={e} color="fg.muted">{e}</Text>)}
            </Box>}
            {/* One Slack, its connections as rows of one panel: never cards that read as peers. */}
            <Box borderWidth="1px" borderColor="border.default" borderRadius="10px" overflow="hidden">
            {shown.map((x, i) => <KindSection key={x.kind} divided={i > 0} kind={x.kind} status={status} scope={scope}
              oauthAvailable={!!status?.oauth_available} oauthWait={oauthWait} oauthError={oauthError}
              onAddToSlack={() => void addToSlack()} onCancelOAuth={() => setOauthWait(false)}
              onOwn={reconnect => setOwn({ kind: x.kind, reconnect })} onChanged={done} />)}
            </Box>
            {note && <Flex gap="8px" align="center" fontSize="13px" color="fg.muted"><Laptop size={14} /><Text as="span">{note}</Text></Flex>}
            {setup && <Flex gap="12px" align="center" wrap="wrap" p="12px 14px" borderRadius="8px" bg="bg.subtle">
              <Box flex="1" minW="240px"><Text fontWeight={600} fontSize="13.5px">Who does this?</Text>
                <Text fontSize="13px" color="fg.muted">Someone who can create apps in your Slack workspace. If your Slack admin must approve apps, Slack will ask them.</Text></Box>
              <Button size="sm" variant="outline" onClick={() => void manifestText().then(m => copyText(adminSteps(setup.kind, m), 'Steps copied — paste them to your Slack admin'))}>
                <Copy size={13} />Send these steps to your Slack admin</Button>
            </Flex>}
          </>}
      </Flex>
    </ModalBody>
  </Modal>
}
