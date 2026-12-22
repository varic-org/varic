import React, { useState } from 'react'
import type { ReactNode } from 'react'
import { Button, Flex, Input, Menu, Modal, Text } from '@varic/ui'
import type { Stream } from '../../../services/devtoolsService'
import { devtoolsService } from '../../../services'

export interface IssueLinkParts {
  /** The menu entries: link a ticket, or change and unlink the one it has. */
  items: ReactNode
  modal: ReactNode
}

/** A workstream's ticket after creation: linked, changed or unlinked from its options menu.
 *  The branch keeps its name; the key reaches the pull request. */
export function useIssueLink({ projectId, stream, onStreamsChanged, onError }: {
  projectId: number
  stream: Stream
  onStreamsChanged: () => void
  onError: (msg: string) => void
}): IssueLinkParts {
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const key = stream.issue?.key ?? ''

  const begin = () => { setDraft(key); setError(null); setOpen(true) }
  const save = () => {
    if (!draft.trim() || busy) return
    setBusy(true)
    setError(null)
    devtoolsService.linkStreamIssue(stream.id, draft.trim(), projectId)
      .then(s => { setOpen(false); onStreamsChanged(); if (s.notice) onError(s.notice) })
      .catch((e: { response?: { data?: { detail?: string } } }) =>
        setError(e?.response?.data?.detail ?? 'Couldn’t link the ticket. Try again.'))
      .finally(() => setBusy(false))
  }
  const unlink = () => {
    devtoolsService.unlinkStreamIssue(stream.id, projectId)
      .then(onStreamsChanged)
      .catch(() => onError('Couldn’t unlink the ticket. Try again.'))
  }

  const items = key
    ? <><Menu.Item onClick={begin}>Change ticket…</Menu.Item><Menu.Item onClick={unlink}>Unlink {key}</Menu.Item></>
    : <Menu.Item onClick={begin}>Link a ticket…</Menu.Item>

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

  return { items, modal }
}
