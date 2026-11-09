import { useCallback, useEffect, useRef, useState } from 'react'
import { boxesApi } from '../../../services/devtoolsService/boxesApi'
import type { BoxInstall, BoxRow } from '../../../services/devtoolsService/boxesApi'
import { extractError } from '../../../utils/apiError'
import { enrolledSince } from './onboardingState'

// "Add a new server": one single-use install command, then a wait for the server that runs
// it. The wait outlives the modal once the command has been copied — closing the dialog is
// not a reason to stop noticing the box arrive — and the checklist's box picker shows the
// same wait as a row.

const WATCH_MS = 3000

export interface PendingServer {
  install: BoxInstall | null
  error: string
  copied: boolean
  /** The command left this page (copied), so the wait carries on after the modal closes. */
  started: boolean
  connected: BoxRow | null
  assign: boolean
}

export function useAddServer({ workspaceId, admin, projectId, reuseBoxId, inline, reinstall = false, onConnected }: {
  workspaceId: number | null
  /** Minting a command is an admin's (R538): for anyone else the hook never calls the server. */
  admin: boolean
  /** null: a box for the workspace alone (Boxes) — nothing to assign it to. */
  projectId: number | null
  /** The project's own box when nothing has ever enrolled it: connect THAT one rather than
   *  leaving an empty box behind a new one. */
  reuseBoxId: number | null
  /** The checklist is showing the command under "Connect a server". */
  inline: boolean
  /** Settings › Box › Reinstall: `reuseBoxId` is a box that has connected before, and stays the
   *  project's — nothing to assign. */
  reinstall?: boolean
  onConnected: () => void
}) {
  const [pending, setPending] = useState<PendingServer | null>(null)
  const [modalOpen, setModalOpen] = useState(false)
  const copiedTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)

  // `fresh` only for "Get a new command": every other ask gets the box's live command back, so a
  // remount or a second tab never voids the one a person already pasted into a terminal.
  const fetchCommand = useCallback((boxId: number | null, fresh = false) => {
    if (workspaceId === null || !admin) return
    const call = boxId === null ? boxesApi.addBox(workspaceId) : boxesApi.installCommand(workspaceId, boxId, fresh)
    call
      .then(install => setPending(p => p && { ...p, install, error: '', copied: false, started: false }))
      .catch(e => setPending(p => p && { ...p, error: extractError(e, 'Varic could not make an install command. Try again.') }))
  }, [workspaceId, admin])

  const begin = useCallback((boxId: number | null = reuseBoxId) => {
    if (!admin) return
    if (pending && !pending.connected && (boxId === reuseBoxId || pending.install?.box.id === boxId)) return
    setPending({ install: null, error: '', copied: false, started: false, connected: null, assign: !reinstall && projectId !== null })
    fetchCommand(boxId)
  }, [admin, pending, reuseBoxId, reinstall, projectId, fetchCommand])

  const open = useCallback(() => { setModalOpen(true); begin() }, [begin])
  /** Boxes › "Show install command": that box's live command, never a new box. */
  const openFor = useCallback((boxId: number) => { setModalOpen(true); begin(boxId) }, [begin])

  // The checklist shows the command inline while no server has ever connected: one command,
  // minted once, shared with the dialog.
  useEffect(() => { if (inline && !pending) begin() }, [inline, pending, begin])

  const copy = useCallback(() => {
    if (!pending?.install) return
    try { void navigator.clipboard?.writeText(pending.install.install_command).catch(() => {}) } catch { /* no clipboard */ }
    setPending(p => p && { ...p, copied: true, started: true })
    clearTimeout(copiedTimer.current)
    copiedTimer.current = setTimeout(() => setPending(p => p && { ...p, copied: false }), 1600)
  }, [pending])

  const newCommand = useCallback(() => {
    if (!pending?.install) return
    fetchCommand(pending.install.box.id, true)
  }, [pending, fetchCommand])

  const setAssign = useCallback((assign: boolean) => setPending(p => p && { ...p, assign }), [])

  // The inline command is the same one: closing the dialog never voids it.
  const cancel = useCallback(() => {
    setModalOpen(false)
    setPending(p => (p?.connected || inline ? p : null))
  }, [inline])

  /** Done, ×, Escape: keep waiting only if the command actually left the page. */
  const close = useCallback(() => {
    setModalOpen(false)
    setPending(p => (p && !p.connected && !p.started && !inline ? null : p))
  }, [inline])

  const install = pending?.install ?? null
  const waiting = !!install && !pending?.connected && (modalOpen || inline || !!pending?.started)
  const assign = !!pending?.assign
  useEffect(() => {
    if (!waiting || !install || workspaceId === null) return
    const boxId = install.box.id
    let arrived = false
    const id = setInterval(() => {
      boxesApi.listBoxes(workspaceId).then(rows => {
        const row = rows.find(r => r.id === boxId)
        if (arrived || !row || !enrolledSince(row, install.box)) return
        arrived = true
        setPending(p => p && { ...p, connected: row })
        const assigned = assign && projectId !== null ? boxesApi.setProjectBox(projectId, row.id) : Promise.resolve(null)
        assigned.catch(() => undefined).finally(onConnected)
      }).catch(() => undefined)
    }, WATCH_MS)
    return () => clearInterval(id)
  }, [waiting, install, workspaceId, projectId, assign, onConnected])

  useEffect(() => () => clearTimeout(copiedTimer.current), [])

  return { pending, modalOpen, open, openFor, copy, newCommand, setAssign, cancel, close }
}
