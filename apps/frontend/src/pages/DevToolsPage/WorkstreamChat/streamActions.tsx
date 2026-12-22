import React, { useState } from 'react'
import type { ReactNode } from 'react'
import { Button, Flex, Input, Menu, Modal, Text } from '@varic/ui'
import type { Stream } from '../../../services/devtoolsService'
import { devtoolsService } from '../../../services'

// A workstream's Rename and Discard: the two menu items and their dialogs.

export interface StreamActions {
  renameItem: ReactNode
  discardItem: ReactNode
  modals: ReactNode
}

export function useStreamActions({
  projectId,
  stream,
  onStreamsChanged,
  onDiscarded,
  onError,
}: {
  projectId: number
  stream: Stream
  onStreamsChanged: () => void
  // After a discard, where the list could be showing the workstream that is gone.
  onDiscarded?: () => void
  // A failed action is said in the caller's error line.
  onError: (msg: string) => void
}): StreamActions {
  const [renameOpen, setRenameOpen] = useState(false)
  const [renameDraft, setRenameDraft] = useState('')
  const [discardOpen, setDiscardOpen] = useState(false)
  const [discardBusy, setDiscardBusy] = useState(false)

  const saveRename = () => {
    setRenameOpen(false)
    const name = renameDraft.trim()
    if (!name || name === stream.name) return
    devtoolsService.renameStream(stream.id, name, projectId).then(onStreamsChanged).catch(() => undefined)
  }

  const confirmDiscard = () => {
    if (discardBusy) return
    setDiscardBusy(true)
    devtoolsService.discardStream(stream.id, projectId)
      .then(() => { setDiscardOpen(false); onStreamsChanged(); onDiscarded?.() })
      .catch((e: { response?: { data?: { detail?: string } } }) =>
        onError(e?.response?.data?.detail ?? 'Could not discard the workstream'))
      .finally(() => setDiscardBusy(false))
  }

  const renameItem = (
    <Menu.Item onClick={() => { setRenameDraft(stream.name); setRenameOpen(true) }}>
      Rename
    </Menu.Item>
  )

  const discardItem = (
    <Menu.Item tone="danger" onClick={() => setDiscardOpen(true)}>Discard workstream&hellip;</Menu.Item>
  )

  const modals = (
    <>
      {/* Rename modal */}
      {renameOpen && (
        <Modal open onOpenChange={(o: boolean) => { if (!o) setRenameOpen(false) }} size="sm" aria-label="Rename workstream">
          <Modal.Body>
            <Text fontSize="15px" fontWeight={700} color="fg.default" mb="12px">Rename workstream</Text>
            <Input
              value={renameDraft}
              onChange={(e: React.ChangeEvent<HTMLInputElement>) => setRenameDraft(e.target.value)}
              onKeyDown={(e: React.KeyboardEvent) => { if (e.key === 'Enter') saveRename(); if (e.key === 'Escape') setRenameOpen(false) }}
              autoFocus
              aria-label="Workstream name"
              fontSize="13px"
            />
            <Flex justify="flex-end" gap="8px" mt="18px">
              <Button variant="ghost" onClick={() => setRenameOpen(false)}>Cancel</Button>
              <Button onClick={saveRename}>Rename</Button>
            </Flex>
          </Modal.Body>
        </Modal>
      )}

      {/* Discard confirm: permanent. */}
      {discardOpen && (
        <Modal open onOpenChange={(o: boolean) => { if (!o && !discardBusy) setDiscardOpen(false) }} size="sm" aria-label="Discard workstream">
          <Modal.Body>
            <Text fontSize="15px" fontWeight={700} color="fg.default" mb="6px">
              Discard &ldquo;{stream.name}&rdquo;?
            </Text>
            <Text fontSize="12.5px" color="fg.muted" mb="4px" lineHeight="1.55">
              This permanently deletes the workstream and its chat history.
            </Text>
            <Text fontSize="12.5px" fontWeight={700} color="fg.default" mb="18px">
              This can&rsquo;t be undone.
            </Text>
            <Flex justify="flex-end" gap="8px">
              <Button variant="ghost" onClick={() => setDiscardOpen(false)} disabled={discardBusy}>Cancel</Button>
              <Button variant="danger" onClick={confirmDiscard} disabled={discardBusy}>
                {discardBusy ? 'Discarding…' : 'Discard workstream'}
              </Button>
            </Flex>
          </Modal.Body>
        </Modal>
      )}
    </>
  )

  return { renameItem, discardItem, modals }
}
