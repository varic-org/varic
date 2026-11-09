import React, { useState } from 'react'
import type { ReactNode } from 'react'
import { Button, Flex, Input, Menu, Modal, Text } from '@varic/ui'
import type { Stream } from '../../../services/devtoolsService'
import { devtoolsService } from '../../../services'
import { isTerminal } from './streamStatus'

// Rename + Discard, defined ONCE. Both surfaces that can act on a stream — the room's
// ⋯ menu (Room/RoomBar) and the Home stream card (Home/StreamCard) — render these very
// menu items and these very modals, so the copy, the confirm semantics, the error
// handling and the gating physically cannot drift apart. Two hand-copied implementations
// is how chat and the harness editor diverged; a third surface gets all of it by calling
// this hook and dropping `renameItem`/`discardItem`/`modals` where it wants them.
//
// The items are returned as separate nodes (rather than one block) so a surface can
// interleave its own entries — RoomBar puts "Target branch" between them.

/** Rename/discard are for live, non-General streams only. Terminal (shipped) streams
 *  are read-only and get "Dismiss from Home" instead. The single gating rule. */
export function canModifyStream(stream: Stream | undefined, isGeneral: boolean): boolean {
  return !isGeneral && !!stream && !isTerminal(stream)
}

export interface StreamActions {
  canModify: boolean
  renameItem: ReactNode
  discardItem: ReactNode
  modals: ReactNode
}

export function useStreamActions({
  projectId,
  stream,
  isGeneral = false,
  onStreamsChanged,
  onDiscarded,
  onError,
}: {
  projectId: number
  stream?: Stream
  isGeneral?: boolean
  onStreamsChanged: () => void
  // Called after a successful discard, for surfaces that could be showing the now-dead
  // stream (the room navigates Home). Home has no selection to strand, so it omits this.
  onDiscarded?: () => void
  // R137: action failures surface through the caller's styled error toast (DevToolsPage's
  // actionError) — required, so no consumer can silently fall back to a native alert.
  onError: (msg: string) => void
}): StreamActions {
  const [renameOpen, setRenameOpen] = useState(false)
  const [renameDraft, setRenameDraft] = useState('')
  const [discardOpen, setDiscardOpen] = useState(false)
  const [discardBusy, setDiscardBusy] = useState(false)

  const saveRename = () => {
    setRenameOpen(false)
    const name = renameDraft.trim()
    if (!stream || !name || name === stream.name) return
    devtoolsService.renameStream(stream.id, name, projectId).then(onStreamsChanged).catch(() => undefined)
  }

  const confirmDiscard = () => {
    if (!stream || discardBusy) return
    setDiscardBusy(true)
    devtoolsService.discardStream(stream.id, projectId)
      .then(() => { setDiscardOpen(false); onStreamsChanged(); onDiscarded?.() })
      .catch((e: { response?: { data?: { detail?: string } } }) =>
        onError(e?.response?.data?.detail ?? 'Could not discard the workstream'))
      .finally(() => setDiscardBusy(false))
  }

  const renameItem = (
    <Menu.Item onClick={() => { if (stream) { setRenameDraft(stream.name); setRenameOpen(true) } }}>
      Rename
    </Menu.Item>
  )

  const discardItem = (
    <Menu.Item tone="danger" onClick={() => setDiscardOpen(true)}>Discard workstream&hellip;</Menu.Item>
  )

  const modals = (
    <>
      {/* Rename modal */}
      {renameOpen && stream && (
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

      {/* Discard confirm — permanent, tickets fall back to General. */}
      {discardOpen && stream && (
        <Modal open onOpenChange={(o: boolean) => { if (!o && !discardBusy) setDiscardOpen(false) }} size="sm" aria-label="Discard workstream">
          <Modal.Body>
            <Text fontSize="15px" fontWeight={700} color="fg.default" mb="6px">
              Discard &ldquo;{stream.name}&rdquo;?
            </Text>
            <Text fontSize="12.5px" color="fg.muted" mb="4px" lineHeight="1.55">
              This permanently deletes the workstream and its chat history. Its tickets move back to General.
            </Text>
            <Text fontSize="12.5px" fontWeight={700} color="fg.default" mb="18px">
              This can&rsquo;t be undone.
            </Text>
            <Flex justify="flex-end" gap="8px">
              <Button variant="ghost" onClick={() => setDiscardOpen(false)} disabled={discardBusy}>Cancel</Button>
              <Button onClick={confirmDiscard} disabled={discardBusy}
                bg="danger.solid" color="fg.onAccent" _hover={{ bg: 'danger.solid', opacity: 0.9 }}>
                {discardBusy ? 'Discarding…' : 'Discard workstream'}
              </Button>
            </Flex>
          </Modal.Body>
        </Modal>
      )}
    </>
  )

  return { canModify: canModifyStream(stream, isGeneral), renameItem, discardItem, modals }
}
