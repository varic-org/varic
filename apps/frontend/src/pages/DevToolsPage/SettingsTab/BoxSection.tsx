// Settings › Box — which box this project runs on, and moving it to another one.
// The move copies first and switches only once the copy has landed, so the steps below
// are the server's (`move-box` state), never a guess made in the browser. Once switched the
// move is done: the old box's cleanup is a note (`boxMoveView.ts`), never a spinner.

import { useState, useEffect, useCallback } from 'react'
import { Box, Flex, Text, Button, Badge, OptionSelect, VaricLoader } from '@varic/ui'
import { Check, Circle } from '@varic/ui/icons'
import { devtoolsService } from '../../../services'
import type { BoxMoveStatus, BoxSummary } from '../../../services'
import { boxesApi } from '../../../services/devtoolsService/boxesApi'
import { extractError } from '../../../utils/apiError'
import { AddServerModal } from '../Onboarding/AddServerModal'
import { MoveBoxConfirm } from '../Onboarding/MoveBoxConfirm'
import { useAddServer } from '../Onboarding/useAddServer'
import { useRemovedBox } from '../Onboarding/useRemovedBox'
import { VersionNotice } from '../Onboarding/VersionNotice'
import {
  isRefusal, canAdminBoxes, preferredBox, reinstallOffer, removeConfirm, versionLabel, versionNotice,
} from '../Onboarding/onboardingState'
import { moveView } from './boxMoveView'

const POLL_MS = 3000

type StepState = 'done' | 'active' | 'todo'

function Step({ state, label }: { state: StepState; label: string }) {
  return (
    <Flex align="center" gap="10px" py="4px">
      <Flex w="18px" justify="center" color={state === 'done' ? 'success.solid' : 'fg.muted'}>
        {state === 'done' ? <Check size={15} />
          : state === 'active' ? <VaricLoader height={12} variant="mono" label={label} />
          : <Circle size={12} />}
      </Flex>
      <Text textStyle="bodySmall" color={state === 'todo' ? 'fg.muted' : 'fg.default'}
        fontWeight={state === 'active' ? 600 : 400}>
        {label}
      </Text>
    </Flex>
  )
}

function OnlineBadge({ box }: { box: BoxSummary }) {
  return <Badge tone={box.online ? 'success' : 'neutral'}>{box.online ? 'Online' : 'Offline'}</Badge>
}

function BoxSection({ projectId, workspaceId }: { projectId: number; workspaceId: number | null }) {
  const [status, setStatus] = useState<BoxMoveStatus | null>(null)
  const [choice, setChoice] = useState<string>('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [admin, setAdmin] = useState(false)
  const [removing, setRemoving] = useState<{ id: number; name: string } | null>(null)
  const [removeBusy, setRemoveBusy] = useState(false)
  const [removeError, setRemoveError] = useState<string | null>(null)
  const [removeRefused, setRemoveRefused] = useState(false)
  const removed = useRemovedBox(workspaceId)
  const showRemoved = removed.show

  const load = useCallback(() => {
    devtoolsService.getBoxMove(projectId)
      .then(s => { setStatus(s); setError(null) })
      .catch(e => setError(extractError(e, "Couldn't load this project's worker. Refresh to try again.")))
  }, [projectId])

  useEffect(() => { load() }, [load])

  // "Add one to move this project" needs the way to add one: the checklist's own dialog, the
  // same single command and the same wait. A box that connects is offered for this project.
  const server = useAddServer({ workspaceId, admin, projectId, reuseBoxId: null, inline: false, onConnected: load })
  // Reinstall runs THIS box's own command again, so the same box comes back: "Add a box" here
  // enrolled a second one and left the project on the dead one (real box, 2026-10-03).
  const reinstaller = useAddServer({
    workspaceId, admin, projectId, reuseBoxId: status?.box?.id ?? null, inline: false, reinstall: true, onConnected: load,
  })

  useEffect(() => {
    if (workspaceId === null) return
    devtoolsService.listWorkspaces()
      .then(ws => setAdmin(canAdminBoxes(ws, workspaceId)))
      .catch(() => setAdmin(false))
  }, [workspaceId])

  const view = status ? moveView(status) : null
  const moving = !!view?.moving
  // An offline old box may never come back: its note is not worth a poll every 3s forever.
  const watching = moving || !!status?.cleanup?.online
  useEffect(() => {
    if (!watching) return
    const t = setInterval(load, POLL_MS)
    return () => clearInterval(t)
  }, [watching, load])

  const remove = useCallback(() => {
    if (!removing || workspaceId === null) return
    setRemoveBusy(true)
    setRemoveError(null)
    boxesApi.removeBox(workspaceId, removing.id)
      .then(() => { setRemoving(null); showRemoved(removing); load() })
      .catch(e => { setRemoveRefused(isRefusal(e)); setRemoveError(extractError(e, 'Could not remove that worker. Please try again.')) })
      .finally(() => setRemoveBusy(false))
  }, [removing, workspaceId, load, showRemoved])

  const move = useCallback((boxId: string) => {
    setBusy(true)
    setError(null)
    devtoolsService.moveBox(projectId, Number(boxId))
      .then(s => { setStatus(s); setChoice('') })
      .catch(e => setError(extractError(e, 'Could not start the move. Please try again.')))
      .finally(() => setBusy(false))
  }, [projectId])

  const cancel = useCallback(() => {
    setBusy(true)
    setError(null)
    devtoolsService.cancelMove(projectId)
      .then(setStatus)
      .catch(e => setError(extractError(e, 'Could not cancel the move. Please try again.')))
      .finally(() => setBusy(false))
  }, [projectId])

  if (status === null) {
    return error
      ? <Text textStyle="bodySmall" color="danger.solid">{error}</Text>
      : null
  }

  const current = status.box
  const others = status.boxes.filter(b => b.id !== current?.id)
  const target = status.boxes.find(b => b.id === status.target_box_id)
  const targetName = target?.name ?? 'the new worker'
  const first = preferredBox(others)
  const picked = choice || (first ? String(first.id) : '')
  const cleanup = view?.cleanup ?? null
  const reinstall = workspaceId === null ? null : reinstallOffer(current, admin)
  // Prominent: the panel below says it. Otherwise another patch (or a member's) is a quiet line.
  const notice = current && !reinstall?.prominent ? versionNotice(current, admin) : null
  const version = current ? versionLabel(current) : ''

  return (
    <Box maxW="640px" display="flex" flexDirection="column" gap="22px">
      <Box>
        <Text textStyle="label" color="fg.muted" mb="8px">This project runs on</Text>
        {current
          ? <Flex align="center" gap="10px">
              <Text textStyle="body" fontWeight={600}>{current.name}</Text>
              <OnlineBadge box={current} />
              {version && <Text textStyle="caption" color="fg.muted">{version}</Text>}
              {reinstall && !reinstall.prominent && !notice && (
                <Button variant="ghost" size="sm" onClick={reinstaller.open}>Reinstall</Button>
              )}
            </Flex>
          : <Text textStyle="bodySmall" color="fg.muted">No worker yet.</Text>}
        {current && notice && (
          <Box mt="8px">
            <VersionNotice notice={notice} name={current.name} onReinstall={reinstall ? reinstaller.open : undefined} />
          </Box>
        )}
        {current && reinstall?.prominent && (
          <Flex align="center" gap="12px" mt="10px" p="10px 14px" borderRadius="6px" border="1px solid"
            borderColor={current.version_state === 'incompatible' ? 'warning.solid' : 'border.default'}
            bg={current.version_state === 'incompatible' ? 'warning.subtle' : 'bg.subtle'} wrap="wrap">
            <Text textStyle="bodySmall" flex="1" lineHeight="1.5">
              {reinstall.lead} Run its install command again on {current.name}. The worker and its projects stay as they are.
            </Text>
            <Button variant="solid" size="sm" onClick={reinstaller.open}>Reinstall</Button>
          </Flex>
        )}
        {cleanup && (
          <Flex align="center" gap="10px" mt="8px" wrap="wrap">
            <Text textStyle="caption" fontSize="12px" color="fg.muted" lineHeight="1.5">{cleanup.text}</Text>
            {admin && cleanup.removable && (
              <Button variant="plain" color="accent.solid" fontSize="12px" fontWeight={400}
                _hover={{ textDecoration: 'underline' }}
                onClick={() => { setRemoveError(null); setRemoveRefused(false); setRemoving(cleanup.removable) }}>
                Remove worker
              </Button>
            )}
          </Flex>
        )}
      </Box>

      {moving && (
        <Box border="1px solid" borderColor="border.default" borderRadius="8px" p="14px 16px">
          <Text textStyle="label" color="fg.muted" mb="6px">Moving to {targetName}</Text>
          <Step
            state="active"
            label={`Copying the code to ${targetName}`}
          />
          <Step state="todo" label="Switching chat and queued tickets" />
          {status.reason && (
            <Text textStyle="caption" fontSize="12px" color="fg.muted" mt="8px" lineHeight="1.5">
              {status.reason}
            </Text>
          )}
          {view?.cancellable && (
            <Button variant="ghost" size="sm" mt="10px" onClick={cancel} disabled={busy}>
              {busy ? 'Cancelling…' : 'Cancel move'}
            </Button>
          )}
        </Box>
      )}

      {status.state === 'failed' && (
        <Box p="10px 14px" borderRadius="6px" bg="danger.subtle" border="1px solid" borderColor="danger.solid">
          <Text textStyle="bodySmall" color="danger.solid" lineHeight="1.5">
            The move to {targetName} didn't happen, so the project is still on {current?.name ?? 'its worker'}.
            {status.reason ? ` ${status.reason}` : ''}
          </Text>
        </Box>
      )}

      {!moving && (
        <Box>
          <Text textStyle="label" color="fg.muted" mb="6px">Move to another worker</Text>
          <Text textStyle="bodySmall" color="fg.muted" mb="14px" lineHeight="1.5">
            Copies this project's code to the other worker, then moves chat and queued tickets to it.
            Work already running finishes where it is. Nothing is lost.
          </Text>
          {others.length === 0
            ? <Flex align="center" gap="12px" wrap="wrap">
                <Text textStyle="bodySmall" color="fg.muted">
                  This workspace has no other worker. Add one to move this project.
                </Text>
                {admin && workspaceId !== null && (
                  <Button variant="ghost" size="sm" onClick={server.open}>Add a worker</Button>
                )}
              </Flex>
            : <Flex align="center" gap="12px">
                <Box w="320px">
                  <OptionSelect
                    size="sm"
                    aria-label="Worker to move to"
                    value={picked}
                    onValueChange={setChoice}
                    disabled={!status.can_move || busy}
                    items={others.map(b => ({
                      value: String(b.id),
                      label: b.name,
                      subtext: b.online ? undefined : 'Offline: the move starts when it connects',
                      endLabel: <OnlineBadge box={b} />,
                    }))}
                  />
                </Box>
                <Button variant="solid" onClick={() => move(picked)} disabled={!status.can_move || busy}>
                  {busy ? 'Starting…' : 'Move'}
                </Button>
              </Flex>}
          {!status.can_move && others.length > 0 && (
            <Text textStyle="caption" fontSize="12px" color="fg.muted" mt="10px">
              Only the project's owner can move it.
            </Text>
          )}
        </Box>
      )}

      {error && <Text textStyle="bodySmall" color="danger.solid">{error}</Text>}

      <AddServerModal open={server.modalOpen} pending={server.pending} projectName="this project"
        onCopy={server.copy} onNewCommand={server.newCommand} onAssign={server.setAssign}
        onCancel={server.cancel} onClose={server.close} />
      <AddServerModal open={reinstaller.modalOpen} pending={reinstaller.pending} projectName="this project"
        reinstall={current?.name ?? 'this worker'}
        onCopy={reinstaller.copy} onNewCommand={reinstaller.newCommand} onAssign={reinstaller.setAssign}
        onCancel={reinstaller.cancel} onClose={reinstaller.close} />

      <MoveBoxConfirm confirm={removing ? { ...removeConfirm(removing), action: 'Remove', danger: true } : null}
        busy={removeBusy} error={removeError} refused={removeRefused} onCancel={() => setRemoving(null)} onMove={remove}
        done={removed.done} onDone={removed.close} />
    </Box>
  )
}

export { BoxSection }
