// The one place Teams is managed (Integrations › Microsoft Teams). Home: the Team connection and
// "Who does this?". Setup: `TeamsSetup`'s guided steps.
import { useEffect, useRef, useState } from 'react'
import { Box, Button, Flex, Link, Modal, ModalBody, ModalCloseButton, StatusBadge, Text, toaster } from '@varic/ui'
import { ArrowDown } from '@varic/ui/icons'
import { agentsTriggerService as service } from '../../services/agentsTriggerService'
import type { ChatScope } from '../../services/agentsTriggerService'
import type { TeamsConnection } from '../../services/agentsTriggerTypes'
import { extractError } from '../../utils/apiError'
import { TEAMS_DOCS } from '../../utils/docs'
import { Spinner } from '../../pages/DevToolsPage/AgentsLocalTab/threadParts'
import { Alert, Facts, KindIcon, UI, WhoDoes, copyText } from '../ChatConnect/parts'
import { ADMIN_NOTE_TOAST, ADMIN_TOAST, FOR_LINE, READ_BODY, SUB, UNAVAILABLE, WHO, adminNote, adminSteps, badge, facts, notListening } from './model'
import { TeamsSetup } from './TeamsSetup'
import { downloadTeamsApp } from './useTeams'

export interface TeamsDialogProps {
  open: boolean
  onClose: () => void
  scope: ChatScope
  status: TeamsConnection | null
  onChanged: (s: TeamsConnection) => void
  /** Opened by a deep link: setup, when it is not connected. */
  start?: boolean
}

function Connected({ s, scope, onSetup, onChanged }: {
  s: TeamsConnection; scope: ChatScope; onSetup: (step: 3 | 4) => void; onChanged: (s: TeamsConnection) => void
}) {
  const [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const disconnect = async () => {
    setBusy(true); setError('')
    try { onChanged(await service.connectTeams(scope, '', '', '')); toaster.create({ description: 'Team Teams connection removed' }) }
    catch (e) { setError(extractError(e, 'Could not disconnect Teams.')) } finally { setBusy(false) }
  }
  const download = () => downloadTeamsApp(scope).catch(e => toaster.create({ description: extractError(e, 'Couldn’t download the Teams app.') }))
  const broken = !s.listening && !s.waiting ? notListening(s) : null
  return <Flex direction="column" gap="12px">
    {s.waiting && <>
      <Text fontSize="13px">Add Varic to a team in Teams.</Text>
      <Text fontSize="12px" color="fg.muted">Already added? Check the messaging endpoint in Azure matches step 1.</Text>
      <Flex gap="8px" wrap="wrap"><Button size="sm" variant="outline" onClick={() => void download()}><ArrowDown size={13} />Download Teams app</Button>
        <Button size="sm" variant="ghost" onClick={() => onSetup(4)}>Show setup</Button></Flex></>}
    {broken && <Alert what={broken.what} vendor="Microsoft" fix={broken.fix}>
      {broken.action === 'Copy admin note'
        ? <Button size="sm" onClick={() => void copyText(adminNote(s.bot_name || 'Varic'), ADMIN_NOTE_TOAST)}>Copy admin note</Button>
        : <Button size="sm" onClick={() => onSetup(3)}>Reconnect</Button>}</Alert>}
    {!s.waiting && <Facts rows={facts(s)} />}
    {s.listening && <Box>
      <Text textStyle="label" color="fg.muted" mb="6px">Add Varic to another team</Text>
      <Text fontSize="13px">In Teams: open the team › ⋯ › Manage team › Apps › Get more apps › <UI>Varic</UI> › Add.</Text>
    </Box>}
    {error && <Text role="alert" fontSize="13px" color="danger.solid">{error}</Text>}
    {confirm
      ? <Box role="group" aria-labelledby="teams-dq" p="12px" borderRadius="8px" bg="danger.subtle">
        <Text id="teams-dq" fontSize="13px"><UI>Disconnect Team?</UI> Team agents stop answering in Teams until you connect again. Your Azure bot stays in Azure.</Text>
        <Flex gap="8px" mt="8px">
          <Button size="sm" variant="danger" disabled={busy} onClick={() => void disconnect()}>Disconnect</Button>
          <Button size="sm" variant="ghost" onClick={() => setConfirm(false)}>Cancel</Button></Flex>
      </Box>
      : <Flex gap="8px">{s.listening && <Button size="sm" variant="ghost" onClick={() => onSetup(3)}>Reconnect</Button>}
        <Button size="sm" variant="ghost" color="danger.solid" onClick={() => setConfirm(true)}>Disconnect</Button></Flex>}
  </Flex>
}

export function TeamsDialog({ open, onClose, scope, status, onChanged, start }: TeamsDialogProps) {
  const [setup, setSetup] = useState<1 | 3 | 4 | null>(null)
  // A deep link opens setup once per opening, as soon as the status says Teams can be set up.
  const linked = useRef(false)
  useEffect(() => {
    if (!open) { setSetup(null); linked.current = false; return }
    if (start && !linked.current && status?.available && !status.connected) { linked.current = true; setSetup(1) }
  }, [open, start, status?.available, status?.connected])
  const b = badge(status)
  const title = setup ? 'Your Teams bot' : 'Microsoft Teams'
  let body
  if (status && !status.available) body = <Text fontSize="13px" color="fg.muted">{UNAVAILABLE}</Text>
  else if (status?.connected) body = <Connected s={status} scope={scope} onSetup={setSetup} onChanged={onChanged} />
  else body = <Flex direction="column" gap="8px">
    <Box><Button size="lg" disabled={!status} onClick={() => setSetup(1)}>Set up your Teams bot</Button></Box>
    <Text fontSize="12px" color="fg.muted">About 5 minutes. You’ll create a bot in Azure, then add it to Teams.{' '}
      <Link href={TEAMS_DOCS} target="_blank" rel="noreferrer" color="accent.solid">Step-by-step guide</Link></Text></Flex>

  return <Modal open={open} onOpenChange={o => { if (!o) onClose() }} size="lg" aria-label={title}>
    <ModalBody>
      <Flex direction="column" gap="16px">
        <Flex align="center" justify="space-between"><Text as="h2" textStyle="h2">{title}</Text><ModalCloseButton /></Flex>
        {setup ? <TeamsSetup scope={scope} status={status} start={setup} onBack={() => setSetup(null)} onSaved={onChanged} />
          : <>
            <Text fontSize="13.5px" color="fg.muted">{SUB}</Text>
            <Box as="section" aria-labelledby="teams-k" p="14px 16px" borderWidth="1px" borderColor="border.default" borderRadius="10px">
              <Flex align="center" gap="8px"><KindIcon kind="cloud" />
                <Text as="h3" id="teams-k" fontWeight={600} fontSize="15px" flex="1">Team</Text>
                {status && status.available && <Flex align="center" gap="6px">{status.waiting && <Spinner />}<StatusBadge label={b.label} tone={b.tone} /></Flex>}</Flex>
              <Text fontSize="12.5px" color="fg.muted" pl="24px">{FOR_LINE}</Text>
              <Flex direction="column" gap="10px" mt="10px" pl="24px">{body}</Flex>
            </Box>
            <Box as="details" fontSize="12px" color="fg.muted"><summary>What Varic can read</summary>
              <Text mt="6px">{READ_BODY}</Text></Box>
            {status?.available && !status.connected && <WhoDoes body={WHO} button="Send these steps to your IT admin"
              onCopy={() => void copyText(adminSteps(status.endpoint), ADMIN_TOAST)} />}
          </>}
      </Flex>
    </ModalBody>
  </Modal>
}
