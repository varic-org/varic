// Boxes — the machines this workspace runs on. Workspace scope: an admin adds a box here with
// no project at all and removes one, any member makes one the default; a project picks its box in its own
// Settings › Box. In the desktop app "This computer" is listed first and is where that workspace
// runs: it adds no server (servers join cloud workspaces). A box that never connected shows its
// install command again and is not the default until it connects. A box on another release
// than its server says so in its row, with Reinstall for an admin.
import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Badge, Box, Button, Flex, Heading, Text } from '@varic/ui'
import { devtoolsService } from '../../../services'
import { boxesApi } from '../../../services/devtoolsService/boxesApi'
import type { BoxRow } from '../../../services/devtoolsService/boxesApi'
import { extractError } from '../../../utils/apiError'
import { pickActiveWorkspace } from '../../../utils/activeWorkspace'
import { AddServerModal } from '../Onboarding/AddServerModal'
import { MoveBoxConfirm } from '../Onboarding/MoveBoxConfirm'
import { VersionNotice } from '../Onboarding/VersionNotice'
import { useAddServer } from '../Onboarding/useAddServer'
import { useRemovedBox } from '../Onboarding/useRemovedBox'
import {
  boxLine, boxRowActions, canAddBox, canAdminBoxes, canManageBoxes, isRefusal, removeConfirm, versionLabel, versionNotice,
} from '../Onboarding/onboardingState'

function rowLine(b: BoxRow, now: number): string {
  if (b.this_computer) return 'Projects on this computer, and agents with no other worker, run here'
  if (!b.enrolled) return 'Not connected yet'
  const version = versionLabel(b)
  return version ? `${boxLine(b, now)} · ${version}` : boxLine(b, now)
}

/** One box's row: its name, what runs there, Default and Online. `children` are its actions,
 *  `notice` the line under it when it runs another release than its server. */
function BoxLine({ b, now, children, notice, onReinstall }: {
  b: BoxRow; now: number; children?: ReactNode; notice?: ReturnType<typeof versionNotice>; onReinstall?: () => void
}) {
  return (
    <Box borderWidth="1px" borderColor="border.default" borderRadius="10px" bg="bg.surface">
      <Flex align="center" gap="12px" px="16px" py="12px">
        <Box flex="1" minW="0">
          <Text fontWeight={600}>{b.this_computer ? 'This computer' : b.name}</Text>
          <Text textStyle="caption" color="fg.muted">{rowLine(b, now)}</Text>
        </Box>
        {b.is_default && <Badge tone="success" variant="outline" size="sm" shape="pill">Default</Badge>}
        <Badge tone={b.online ? 'success' : 'neutral'} variant="subtle" size="sm" shape="pill">
          {b.online ? 'Online' : 'Offline'}
        </Badge>
        {children}
      </Flex>
      {notice && (
        <Box px="16px" pb="12px" mt="-4px"><VersionNotice notice={notice} name={b.name} onReinstall={onReinstall} /></Box>
      )}
    </Box>
  )
}

/** Settings › This computer in the desktop app: this computer's own box row, read-only. It is
 *  not one of the team's boxes (those are the Varic server's Boxes page). */
export function ThisComputerStatus() {
  const [rows, setRows] = useState<BoxRow[] | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    devtoolsService.listWorkspaces()
      .then(ws => {
        const active = pickActiveWorkspace(ws)
        return active ? boxesApi.listBoxes(active.id) : []
      })
      .then(boxes => setRows(boxes.filter(b => b.this_computer)))
      .catch(e => setError(extractError(e, 'Couldn’t read this computer’s status.')))
  }, [])
  const now = Date.now()
  if (error) return <Text role="alert" textStyle="bodySmall" color="danger.solid">{error}</Text>
  if (rows === null) return <Text color="fg.muted">Loading…</Text>
  return <Flex direction="column" gap="12px" maxW="720px">{rows.map(b => <BoxLine key={b.id} b={b} now={now} />)}</Flex>
}

export default function WorkspaceBoxes() {
  const [workspaceId, setWorkspaceId] = useState<number | null>(null)
  const [canManage, setCanManage] = useState(false)
  const [admin, setAdmin] = useState(false)
  const [boxes, setBoxes] = useState<BoxRow[] | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [removing, setRemoving] = useState<BoxRow | null>(null)
  const [removeError, setRemoveError] = useState<string | null>(null)
  const [removeRefused, setRemoveRefused] = useState(false)
  const [reinstalling, setReinstalling] = useState<BoxRow | null>(null)
  const removed = useRemovedBox(workspaceId)
  const showRemoved = removed.show

  useEffect(() => {
    devtoolsService.listWorkspaces()
      .then(ws => {
        const active = pickActiveWorkspace(ws)
        setWorkspaceId(active?.id ?? null)
        setCanManage(canManageBoxes(ws, active?.id ?? null))
        setAdmin(canAdminBoxes(ws, active?.id ?? null))
        if (!active) setError('No active workspace.')
      })
      .catch(e => setError(extractError(e, 'Couldn’t read your workspace.')))
  }, [])

  const load = useCallback(() => {
    if (workspaceId === null) return
    boxesApi.listBoxes(workspaceId)
      .then(rows => { setBoxes(rows); setError('') })
      .catch(e => setError(extractError(e, 'Couldn’t read this workspace’s workers.')))
  }, [workspaceId])
  useEffect(() => { load() }, [load])

  const makeDefault = useCallback((b: BoxRow) => {
    if (workspaceId === null) return
    setBusy(true)
    boxesApi.setDefaultBox(workspaceId, b.id)
      .then(load)
      .catch(e => setError(extractError(e, `Couldn’t make ${b.name} the default.`)))
      .finally(() => setBusy(false))
  }, [workspaceId, load])

  const remove = useCallback(() => {
    if (!removing || workspaceId === null) return
    setBusy(true)
    setRemoveError(null)
    boxesApi.removeBox(workspaceId, removing.id)
      .then(rows => { setBoxes(rows); setRemoving(null); showRemoved(removing); load() })
      .catch(e => { setRemoveRefused(isRefusal(e)); setRemoveError(extractError(e, 'Could not remove that worker. Please try again.')) })
      .finally(() => setBusy(false))
  }, [removing, workspaceId, load, showRemoved])

  const server = useAddServer({ workspaceId, admin, projectId: null, reuseBoxId: null, inline: false, onConnected: load })
  // Reinstall runs THAT box's own command again (`openFor`), so the same box comes back.
  const reinstaller = useAddServer({
    workspaceId, admin, projectId: null, reuseBoxId: reinstalling?.id ?? null, inline: false, reinstall: true, onConnected: load,
  })
  const now = Date.now()
  const local = boxes?.some(b => b.this_computer) ?? false

  return (
    <Box h="100%" overflowY="auto" px="28px" py="20px">
      <Flex maxW="720px" align="center" justify="space-between" mb="8px">
        <Heading level={2}>Workers</Heading>
        {canAddBox(boxes, admin) && <Button variant="outline" size="sm" onClick={server.open}>+ Add a worker</Button>}
      </Flex>
      <Text maxW="720px" textStyle="bodySmall" color="fg.muted" mb="16px">
        {local
          ? 'This workspace runs on this computer. Workers belong to cloud workspaces.'
          : 'The machines your agents, chats and projects run on. Add one any time — no project needed. New projects land on the default worker.'}
      </Text>
      {error && <Text role="alert" textStyle="bodySmall" color="danger.solid" mb="12px">{error}</Text>}
      {!error && boxes === null && <Text color="fg.muted">Loading…</Text>}
      {boxes?.length === 0 && (
        <Text textStyle="bodySmall" color="fg.muted">This workspace has no worker yet.</Text>
      )}
      <Flex direction="column" gap="12px" maxW="720px">
        {boxes?.map(b => (
          <BoxLine key={b.id} b={b} now={now} notice={versionNotice(b, admin)}
            onReinstall={() => { setReinstalling(b); reinstaller.openFor(b.id) }}>
            {boxRowActions(b, canManage, admin).includes('install') && (
              <Button variant="ghost" size="sm" onClick={() => server.openFor(b.id)}>Show install command</Button>
            )}
            {boxRowActions(b, canManage, admin).includes('default') && (
              <Button variant="ghost" size="sm" disabled={busy} onClick={() => makeDefault(b)}>Make default</Button>
            )}
            {boxRowActions(b, canManage, admin).includes('remove') && (
              <Button variant="ghost" size="sm" disabled={busy} aria-label={`Remove ${b.name}`}
                onClick={() => { setRemoveError(null); setRemoveRefused(false); setRemoving(b) }}>Remove</Button>
            )}
          </BoxLine>
        ))}
      </Flex>
      <AddServerModal open={server.modalOpen} pending={server.pending}
        onCopy={server.copy} onNewCommand={server.newCommand} onAssign={server.setAssign}
        onCancel={() => { server.cancel(); load() }} onClose={() => { server.close(); load() }} />
      <AddServerModal open={reinstaller.modalOpen} pending={reinstaller.pending} reinstall={reinstalling?.name ?? 'this worker'}
        onCopy={reinstaller.copy} onNewCommand={reinstaller.newCommand} onAssign={reinstaller.setAssign}
        onCancel={() => { reinstaller.cancel(); load() }} onClose={() => { reinstaller.close(); load() }} />
      <MoveBoxConfirm confirm={removing ? { ...removeConfirm(removing), action: 'Remove', danger: true } : null}
        busy={busy} error={removeError} refused={removeRefused} onCancel={() => setRemoving(null)} onMove={remove}
        done={removed.done} onDone={removed.close} />
    </Box>
  )
}
