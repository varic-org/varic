import { useState } from 'react'
import { Button, Flex, Input, Menu, MenuContent, MenuItem, MenuTrigger, Text } from '@varic/ui'
import { MoreHorizontal } from '@varic/ui/icons'
import { agentsLocalService as service } from '../../../services/agentsLocalService'
import { extractError } from '../../../utils/apiError'

export function useChatEdit(agentId: number, onChanged: () => void) {
  const [renaming, setRenaming] = useState<number | null>(null)
  const [deleting, setDeleting] = useState<number | null>(null)
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const run = async (fn: () => Promise<unknown>, failure: string) => {
    setBusy(true); setError('')
    try { await fn(); setRenaming(null); setDeleting(null); onChanged() }
    catch (e) { setError(extractError(e, failure)) }
    finally { setBusy(false) }
  }
  return {
    renaming, deleting, draft, busy, error, setDraft,
    rename: (session: number, title: string) => { setRenaming(session); setDeleting(null); setDraft(title); setError('') },
    askDelete: (session: number) => { setDeleting(session); setRenaming(null); setError('') },
    cancel: () => { setRenaming(null); setDeleting(null); setError('') },
    save: (session: number) => run(() => service.renameChat(agentId, session, draft), 'Could not rename the chat.'),
    remove: (session: number) => run(() => service.deleteChat(agentId, session), 'Could not delete the chat.'),
  }
}

type Edit = ReturnType<typeof useChatEdit>

export function ChatMenu({ onRename, onDelete, running }: { onRename: () => void; onDelete: () => void; running: boolean }) {
  return <Menu positioning={{ placement: 'bottom-end' }}>
    <MenuTrigger asChild><Button variant="ghost" size="sm" px="6px" aria-label="Chat actions"><MoreHorizontal size={16} /></Button></MenuTrigger>
    <MenuContent>
      <MenuItem value="rename" onClick={onRename}>Rename</MenuItem>
      <MenuItem value="delete" tone="danger" disabled={running} onClick={onDelete}>{running ? 'Delete (stop the task first)' : 'Delete'}</MenuItem>
    </MenuContent>
  </Menu>
}

export function RenameField({ edit, session }: { edit: Edit; session: number }) {
  return <Flex align="center" gap="8px" flex="1" minW="0">
    <Input autoFocus h="32px" aria-label="Chat title" value={edit.draft} maxLength={200}
      onChange={e => edit.setDraft(e.target.value)}
      onKeyDown={e => { if (e.key === 'Enter') void edit.save(session); if (e.key === 'Escape') edit.cancel() }} />
    <Button size="sm" disabled={edit.busy || !edit.draft.trim()} onClick={() => void edit.save(session)}>Save</Button>
    <Button size="sm" variant="ghost" onClick={edit.cancel}>Cancel</Button>
  </Flex>
}

export function DeleteConfirm({ edit, session }: { edit: Edit; session: number }) {
  return <Flex align="center" gap="10px" p="8px 12px" bg="danger.subtle" borderRadius="10px" role="alertdialog">
    <Text flex="1" fontSize="13.5px">Delete this chat and everything in it? This can’t be undone.</Text>
    <Button size="sm" variant="danger" disabled={edit.busy} onClick={() => void edit.remove(session)}>Delete</Button>
    <Button size="sm" variant="ghost" onClick={edit.cancel}>Keep it</Button>
  </Flex>
}
