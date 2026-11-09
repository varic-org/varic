import { useCallback, useEffect, useRef, useState } from 'react'
import { Button, Flex, Modal, Text } from '@varic/ui'
import { CommandLine } from './InstallCommand'

export interface BoxConfirm {
  title: string
  body: string
  /** The confirm button. Absent: "Move". */
  action?: string
  danger?: boolean
}

/** What the dialog says once a removal has worked. `command` is null while it is fetched. */
export interface BoxRemoved {
  title: string
  body: string
  caption: string
  command: string | null
}

// The picker's one question before a move (the same move Settings › Box starts) or a box's
// removal. Mounted always and toggled, like AddServerModal: a dialog mounted already-open from a
// menu item was closed again at once by the menu handing focus back to its trigger.
export function MoveBoxConfirm({ confirm, busy, error, refused = false, done = null, onCancel, onMove, onDone }: {
  confirm: BoxConfirm | null
  busy: boolean
  error: string | null
  /** The server said no for a reason pressing again cannot change (a 409): only Cancel is left. */
  refused?: boolean
  /** A removal that worked: the dialog stays and shows how to take the box off its server. */
  done?: BoxRemoved | null
  onCancel: () => void
  onMove: () => void
  onDone?: () => void
}) {
  // Keeps its words through the close animation instead of blanking as it fades.
  const last = useRef(confirm)
  if (confirm) last.current = confirm
  const shown = last.current
  const lastDone = useRef(done)
  if (done) lastDone.current = done
  else if (confirm) lastDone.current = null
  const gone = lastDone.current

  const [copied, setCopied] = useState(false)
  const copiedTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const command = done?.command ?? null
  const copy = useCallback(() => {
    if (!command) return
    try { void navigator.clipboard?.writeText(command).catch(() => {}) } catch { /* no clipboard */ }
    setCopied(true)
    clearTimeout(copiedTimer.current)
    copiedTimer.current = setTimeout(() => setCopied(false), 1600)
  }, [command])
  useEffect(() => () => clearTimeout(copiedTimer.current), [])

  // The Remove button that had focus is gone: the new words are where a reader starts.
  const title = useRef<HTMLParagraphElement>(null)
  const removed = !!done
  useEffect(() => { if (removed) title.current?.focus() }, [removed])

  return (
    <Modal open={confirm !== null || removed} size="sm"
      onOpenChange={o => { if (o) return; if (removed) onDone?.(); else if (!busy) onCancel() }}
      aria-label={gone?.title ?? shown?.title ?? 'Move to another worker'}>
      {gone ? (
        <Modal.Body>
          <Text ref={title} tabIndex={-1} fontSize="15px" fontWeight={700} color="fg.default" mb="6px">{gone.title}</Text>
          <Text fontSize="13px" color="fg.muted" lineHeight="1.5" mb="8px">{gone.body}</Text>
          <CommandLine command={gone.command} placeholder="Getting the command…" copied={copied}
            onCopy={copy} copyLabel="Copy uninstall command" />
          <Text fontSize="12px" lineHeight="1.4" color="fg.muted" mb="18px">{gone.caption}</Text>
          <Flex justify="flex-end">
            <Button variant="solid" onClick={onDone}>Done</Button>
          </Flex>
        </Modal.Body>
      ) : (
        <Modal.Body>
          <Text fontSize="15px" fontWeight={700} color="fg.default" mb="6px">{shown?.title}</Text>
          <Text fontSize="13px" color="fg.muted" lineHeight="1.5" mb="18px">{shown?.body}</Text>
          {error && <Text role="alert" fontSize="12px" color="danger.solid" mb="12px">{error}</Text>}
          <Flex justify="flex-end" gap="8px">
            <Button variant="ghost" onClick={onCancel} disabled={busy}>Cancel</Button>
            <Button variant={shown?.danger ? 'danger' : 'solid'} onClick={onMove} disabled={busy || refused}>
              {busy ? 'Working…' : shown?.action ?? 'Move'}
            </Button>
          </Flex>
        </Modal.Body>
      )}
    </Modal>
  )
}
