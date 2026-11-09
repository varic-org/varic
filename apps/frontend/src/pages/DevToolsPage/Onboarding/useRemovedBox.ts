import { useCallback, useMemo, useState } from 'react'
import { boxesApi } from '../../../services/devtoolsService/boxesApi'
import type { BoxRemoved } from './MoveBoxConfirm'
import { UNINSTALL_FALLBACK, removedNotice } from './onboardingState'

// After a box is removed: what the confirm dialog turns into. The removal already worked, so a
// command that cannot be fetched is the box's own command, never an error.
export function useRemovedBox(workspaceId: number | null) {
  const [removed, setRemoved] = useState<{ name: string } | null>(null)
  const [command, setCommand] = useState<string | null>(null)

  const show = useCallback((box: { name: string }) => {
    setRemoved({ name: box.name })
    setCommand(null)
    if (workspaceId === null) { setCommand(UNINSTALL_FALLBACK); return }
    boxesApi.uninstallCommand(workspaceId).then(setCommand).catch(() => setCommand(UNINSTALL_FALLBACK))
  }, [workspaceId])

  const close = useCallback(() => setRemoved(null), [])
  const done = useMemo<BoxRemoved | null>(
    () => (removed ? { ...removedNotice(removed), command } : null), [removed, command])
  return { done, show, close }
}
