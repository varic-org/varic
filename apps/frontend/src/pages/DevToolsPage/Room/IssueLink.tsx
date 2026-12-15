// A workstream's issue in the room: the chip after the workstream pill (only when it has one),
// "Link an issue…" in the ⋯ menu (only when it has none), the paste-a-key dialog, and the
// strip that says a key linked after creation reaches the PR title, not the branch — or, when
// the workspace requires a key, why this workstream's work is waiting (the one case a
// workstream with no issue shows anything about issues: the rule asked for one). A branch named
// before its key, with a refused delivery, is offered Push under a different name, the keyed
// name filled in (`keyed_push`).
// Returned as separate nodes, the `useStreamActions` way, so RoomBar places each.

import React, { useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Flex, Input, Menu, Modal, Text, VendorMark } from '@varic/ui'
import { ChevronDown, ExternalLink } from '@varic/ui/icons'
import type { Stream } from '../../../services/devtoolsService'
import { devtoolsService } from '../../../services'
import { RenameDeliveryEditor } from '../TicketsTab/RenameDeliveryEditor'
import { issueView } from './issueState'

export interface IssueLinkParts {
  chip: ReactNode
  linkItem: ReactNode
  strip: ReactNode
  modal: ReactNode
}

export function useIssueLink({ projectId, stream, canModify, onStreamsChanged, onError }: {
  projectId: number
  stream?: Stream
  canModify: boolean
  onStreamsChanged: () => void
  onError: (msg: string) => void
}): IssueLinkParts {
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [pushing, setPushing] = useState(false)
  const view = issueView(stream?.issue)

  const begin = () => { setDraft(view?.key ?? ''); setError(null); setOpen(true) }
  const save = () => {
    if (!stream || !draft.trim() || busy) return
    setBusy(true)
    setError(null)
    devtoolsService.linkStreamIssue(stream.id, draft.trim(), projectId)
      .then(s => { setOpen(false); onStreamsChanged(); if (s.notice) onError(s.notice) })
      .catch((e: { response?: { data?: { detail?: string } } }) =>
        setError(e?.response?.data?.detail ?? 'Couldn’t link the ticket. Try again.'))
      .finally(() => setBusy(false))
  }
  const unlink = () => {
    if (!stream) return
    devtoolsService.unlinkStreamIssue(stream.id, projectId)
      .then(onStreamsChanged)
      .catch(() => onError('Couldn’t unlink the ticket. Try again.'))
  }

  const chip = view && (
    <Menu>
      <Menu.Trigger asChild>
        <Button
          variant="ghost" aria-label={view.label} title={view.label}
          display="inline-flex" alignItems="center" gap="6px"
          h="28px" px="10px" borderRadius="full" border="1px solid" borderColor="border.default"
          bg="bg.surface" fontFamily="mono" fontSize="12px" fontWeight={600} color="fg.default"
          maxW="360px" _hover={{ bg: 'bg.hover' }}
        >
          {view.mark && <VendorMark id={view.mark} size={18} tone="brand" />}
          {view.key}
          {view.title && (
            <Text as="span" fontFamily="body" fontWeight={500} color="fg.muted" truncate>{view.title}</Text>
          )}
          <ChevronDown size={12} />
        </Button>
      </Menu.Trigger>
      <Menu.Content>
        {view.href && (
          <Menu.Item onClick={() => window.open(view.href, '_blank', 'noopener')}>
            <ExternalLink size={13} /> Open {view.key}
          </Menu.Item>
        )}
        {canModify && (
          <>
            <Menu.Item onClick={begin}>Change ticket…</Menu.Item>
            <Menu.Item onClick={unlink}>Unlink</Menu.Item>
          </>
        )}
      </Menu.Content>
    </Menu>
  )

  const linkItem = !view && canModify && <Menu.Item onClick={begin}>Link a ticket…</Menu.Item>

  const held = stream?.held_reason
  const strip = held ? (
    <Flex role="status" px="16px" py="8px" bg="warning.subtle" borderBottom="1px solid" borderColor="border.default"
      align="center" gap="12px">
      <Text fontSize="12.5px" color="fg.default" flex="1">{held}</Text>
      {!view && canModify && <Button size="sm" variant="outline" onClick={begin}>Link a ticket…</Button>}
      {stream?.keyed_push && canModify && (
        <Button size="sm" variant="outline" onClick={() => setPushing(true)}>Push under a name with the key…</Button>
      )}
    </Flex>
  ) : view?.note && (
    <Box role="status" px="16px" py="8px" bg="bg.subtle" borderBottom="1px solid" borderColor="border.default">
      <Text fontSize="12.5px" color="fg.default">{view.note}</Text>
    </Box>
  )

  const modal = open && (
    <Modal open onOpenChange={(o: boolean) => { if (!o && !busy) setOpen(false) }} size="sm" aria-label="Link a ticket">
      <Modal.Body>
        <Text fontSize="15px" fontWeight={700} color="fg.default" mb="12px">Link a ticket</Text>
        <Text fontSize="10px" fontWeight={700} letterSpacing="0.06em" color="fg.muted" mb="4px" aria-hidden="true">
          TICKET KEY
        </Text>
        <Input
          aria-label="Ticket key" placeholder="PROJ-123" value={draft} autoFocus fontFamily="mono" fontSize="13px"
          onChange={(e: React.ChangeEvent<HTMLInputElement>) => { setDraft(e.target.value); setError(null) }}
          onKeyDown={(e: React.KeyboardEvent) => { if (e.key === 'Enter') save() }}
          aria-invalid={!!error} aria-describedby="stream-issue-help"
        />
        <Text id="stream-issue-help" role="status" fontSize="12px" mt="4px" lineHeight="1.5"
          color={error ? 'danger.solid' : 'fg.muted'}>
          {error ?? 'The branch keeps its name. The key goes in the pull request title and description.'}
        </Text>
        <Flex justify="flex-end" gap="8px" mt="18px">
          <Button variant="ghost" onClick={() => setOpen(false)} disabled={busy}>Cancel</Button>
          <Button onClick={save} disabled={busy || !draft.trim()}>{busy ? 'Linking…' : 'Link'}</Button>
        </Flex>
      </Modal.Body>
    </Modal>
  )

  const push = stream?.keyed_push
  const pushModal = pushing && push && (
    <Modal open onOpenChange={(o: boolean) => { if (!o) setPushing(false) }} size="md" aria-label="Push under a different name">
      <Modal.Body>
        <Text fontSize="15px" fontWeight={700} color="fg.default" mb="12px">Push under a different name</Text>
        <RenameDeliveryEditor
          ticketId={push.ticket_id} projectId={projectId} startName={push.branch}
          onSent={() => { setPushing(false); onStreamsChanged() }}
          onCancel={() => setPushing(false)}
        />
      </Modal.Body>
    </Modal>
  )

  return { chip, linkItem, strip, modal: <>{modal}{pushModal}</> }
}
