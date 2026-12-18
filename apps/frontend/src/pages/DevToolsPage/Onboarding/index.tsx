import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { devtoolsService } from '../../../services'
import { boxesApi } from '../../../services/devtoolsService/boxesApi'
import type { BoxRow, ReadinessStep } from '../../../services/devtoolsService/boxesApi'
import { setupApi } from '../../../services/devtoolsService/setupApi'
import { extractError } from '../../../utils/apiError'
import type { Tab } from '../tabs'
import { AddServerModal } from './AddServerModal'
import { BoxPicker } from './BoxPicker'
import { ChecklistPanel } from './ChecklistPanel'
import { ChecklistRailItem } from './ChecklistRailItem'
import { AskAnAdmin, ConnectInline } from './InstallCommand'
import { MoveBoxConfirm } from './MoveBoxConfirm'
import {
  CHECKLIST_PARAM, boxAdminActions, boxStatus, boxStepDuringMove, dismissedKey, isLocal, isRefusal, canAdminBoxes, canManageBoxes,
  moveConfirm, moveEnded, openedKey, opensOnArrival, railItemVisible, removeConfirm, ringView,
  setupActionOpensTab, setupRepoOpensChecklist, stayConfirm,
} from './onboardingState'
import type { BoxAdminAction } from './onboardingState'
import { useAddServer } from './useAddServer'
import { useReadiness } from './useReadiness'
import { useRemovedBox } from './useRemovedBox'


function readFlag(key: string): boolean {
  try { return localStorage.getItem(key) === '1' } catch { return false }
}

function writeFlag(key: string) {
  try { localStorage.setItem(key, '1') } catch { /* private window */ }
}

function clearFlag(key: string) {
  try { localStorage.removeItem(key) } catch { /* private window */ }
}

/** The panel was open when this project was last on screen and nobody closed it — so a reload
 *  or a remount puts it back instead of hiding it behind "Get started". */
function stillOpenKey(projectId: number): string {
  return `varic.checklist.stillOpen.${projectId}`
}

function readDismissed(projectId: number | null): boolean {
  return projectId !== null && readFlag(dismissedKey(projectId))
}

// The setup checklist, whole: its data, its open state, the box picker and the add-server
// flow. Returns ELEMENTS for shell.tsx to place — the rail item at the top of the rail, the
// panel beside it — so the page hub gains one call, not a dozen pieces of state.
export function useOnboarding({ projectId, projectName, tab, onGo }: {
  projectId: number | null
  projectName: string
  /** The open tab. Your box already says what the box is doing; the checklist never covers it. */
  tab: Tab | null
  onGo: (tab: Tab, section?: string) => void
}) {
  const { readiness, refresh } = useReadiness(projectId)
  const [searchParams, setSearchParams] = useSearchParams()
  const [dismissed, setDismissed] = useState(() => readDismissed(projectId))
  const [open, setOpen] = useState(false)
  const [loading, setLoading] = useState(false)
  const [pickerOpen, setPickerOpen] = useState(false)
  const [boxes, setBoxes] = useState<BoxRow[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<{ key: string; message: string } | null>(null)
  const [moveTo, setMoveTo] = useState<BoxRow | null>(null)
  const [moving, setMoving] = useState(false)
  const [moveError, setMoveError] = useState<string | null>(null)
  const [removeTarget, setRemoveTarget] = useState<BoxRow | null>(null)
  const [stayOn, setStayOn] = useState<BoxRow | null>(null)
  const [movingTo, setMovingTo] = useState<string | null>(null)
  const movingRef = useRef<string | null>(null)
  const [refused, setRefused] = useState(false)
  const [member, setMember] = useState(false)
  const [admin, setAdmin] = useState(false)
  const arrivedFor = useRef<number | null>(null)
  const shownFor = useRef<number | null>(null)
  const pid = projectId
  const workspaceId = readiness?.workspace_id ?? null
  const local = readiness !== null && isLocal(readiness)
  const removed = useRemovedBox(workspaceId)
  const showRemoved = removed.show

  // Leaving a project or the tab hides the panel, and counts as closing it: no reopen on reload.
  useEffect(() => {
    // StrictMode runs this twice on mount: only a different project counts as leaving one
    if (shownFor.current !== null && shownFor.current !== projectId) clearFlag(stillOpenKey(shownFor.current))
    shownFor.current = projectId
    setDismissed(readDismissed(projectId))
    setOpen(false)
    setBoxes([])
    setError(null)
    setMoveTo(null)
    setRemoveTarget(null)
    setStayOn(null)
    movingRef.current = null
    setMovingTo(null)
  }, [projectId])

  useEffect(() => {
    if (workspaceId === null) return
    devtoolsService.listWorkspaces()
      .then(ws => { setMember(canManageBoxes(ws, workspaceId)); setAdmin(canAdminBoxes(ws, workspaceId)) })
      .catch(() => { setMember(false); setAdmin(false) })
  }, [workspaceId])

  // A move copies before it switches, so the box step says "Moving to …" until the server
  // says the project is on the new box (or the copy failed).
  const showMoving = useCallback((name: string | null) => { movingRef.current = name; setMovingTo(name) }, [])
  const loadMove = useCallback(() => {
    if (projectId === null) return
    devtoolsService.getBoxMove(projectId)
      .then(s => {
        if (moveEnded(movingRef.current, s.state)) { void refresh().finally(() => showMoving(null)); return }
        showMoving(s.state === 'cloning' ? s.boxes.find(b => b.id === s.target_box_id)?.name ?? 'the new worker' : null)
      })
      .catch(() => showMoving(null))
  }, [projectId, refresh, showMoving])
  useEffect(() => { if (readiness && !local) loadMove() }, [readiness, local, loadMove])
  useEffect(() => {
    if (movingTo === null) return
    const t = setInterval(loadMove, 3000)
    return () => clearInterval(t)
  }, [movingTo, loadMove])

  // Opens by itself once per PROJECT, on the first visit that still has something to do. The
  // page remounts on navigation, so a ref alone reopened it over every page.
  useEffect(() => {
    if (!readiness || projectId === null || arrivedFor.current === projectId) return
    arrivedFor.current = projectId
    const opened = readFlag(openedKey(projectId)) && !readFlag(stillOpenKey(projectId))
    if (!opensOnArrival(readiness, { dismissed: readDismissed(projectId), opened, tab })) return
    writeFlag(openedKey(projectId))
    writeFlag(stillOpenKey(projectId))
    setOpen(true)
  }, [readiness, projectId, tab])

  useEffect(() => {
    if (tab !== 'runner') return
    setOpen(false)
    setPickerOpen(false)
    if (projectId !== null) clearFlag(stillOpenKey(projectId))
  }, [tab, projectId])

  const loadBoxes = useCallback(() => {
    if (workspaceId === null) return
    boxesApi.listBoxes(workspaceId).then(setBoxes).catch(() => undefined)
  }, [workspaceId])
  useEffect(() => { if (open) loadBoxes() }, [open, loadBoxes])

  const onConnected = useCallback(() => { void refresh(); loadBoxes() }, [refresh, loadBoxes])
  const reuseBoxId = readiness?.box && readiness.box.last_seen_at === null ? readiness.box.id : null
  const visible = railItemVisible(readiness, dismissed)
  const inline = open && visible && workspaceId !== null && boxStatus(readiness) === 'none'
  const server = useAddServer({ workspaceId, admin, projectId: pid, reuseBoxId, inline, onConnected })

  const openPanel = useCallback(() => {
    setOpen(true)
    if (projectId !== null) writeFlag(stillOpenKey(projectId))
    setLoading(true)
    refresh().finally(() => setLoading(false))
  }, [refresh, projectId])

  const closePanel = useCallback(() => {
    setOpen(false)
    setPickerOpen(false)
    if (projectId !== null) clearFlag(stillOpenKey(projectId))
    if (readiness?.complete && projectId !== null) {
      writeFlag(dismissedKey(projectId))
      setDismissed(true)
    }
    document.getElementById('onboarding-rail-item')?.focus()
  }, [readiness, projectId])

  const go = useCallback((tab: Tab, section?: string) => {
    setOpen(false)
    if (projectId !== null) clearFlag(stillOpenKey(projectId))
    onGo(tab, section)
  }, [onGo, projectId])

  // "Setup repo" on a cloud project: the checklist until setup is done, How to run after.
  const wantsChecklist = searchParams.get(CHECKLIST_PARAM) !== null
  useEffect(() => {
    if (!wantsChecklist || !readiness) return
    // A checklist that is not shown (dismissed) would swallow the press: How to run instead.
    const toChecklist = !isLocal(readiness) && setupRepoOpensChecklist(readiness) && visible  // local: How to run
    // ONE write: two setSearchParams in a row each start from the same URL, so the second
    // would put the flag straight back.
    setSearchParams(p => {
      const n = new URLSearchParams(p)
      n.delete(CHECKLIST_PARAM)
      if (!toChecklist) { n.set('tab', 'setup'); for (const k of ['stream', 'sview', 'run', 'origin', 'section']) n.delete(k) }
      return n
    }, { replace: true })
    if (toChecklist) openPanel()
    else {
      setOpen(false)
      if (projectId !== null) clearFlag(stillOpenKey(projectId))
    }
  }, [wantsChecklist, readiness, visible, setSearchParams, openPanel, projectId])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || server.modalOpen || pickerOpen) return
      if ((document.activeElement as HTMLElement | null)?.closest('[role="menu"],[role="dialog"][aria-modal="true"]')) return
      closePanel()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open, server.modalOpen, pickerOpen, closePanel])

  const fail = (key: string) => (e: unknown) => setError({ key, message: extractError(e, 'That didn’t go through. Try again.') })

  const startSetup = useCallback(() => {
    if (pid === null) return
    setBusy(true)
    setError(null)
    let ctl: AbortController | null = null
    let settled = false
    const settle = () => {
      if (settled) return
      settled = true
      setBusy(false)
      ctl?.abort()
      void refresh()
    }
    // Watching is not running: aborting this stream leaves the run going on the box.
    ctl = setupApi.capture(pid, [], settle, settle,
      message => { setError({ key: 'setup', message }); settle() }, settle)
    setTimeout(() => void refresh(), 1500)
  }, [pid, refresh])

  const onAction = useCallback((step: ReadinessStep) => {
    if (pid === null) return
    if (step.action === 'retry_rulebook' || step.action === 'scan_rulebook') {
      setBusy(true)
      // A local rulebook starts off (`store/schema.py`): the press is the consent to turn it on.
      const on = step.action === 'scan_rulebook' ? devtoolsService.setRulebookEnabled(pid, true) : Promise.resolve()
      on.then(() => devtoolsService.rescanRulebook(pid)).then(() => refresh()).catch(fail('rulebook')).finally(() => setBusy(false))
      return
    }
    if (setupActionOpensTab(step)) go('setup')
    else startSetup()
  }, [pid, refresh, startSetup, go])

  const onCancelQueued = useCallback(() => {
    if (pid === null) return
    boxesApi.cancelQueuedSetup(pid).then(() => refresh()).catch(fail('setup'))
  }, [pid, refresh])

  // Another box is a move (copy first, switch on landing), so it asks first, as Settings › Box
  // does. A project with no box yet has nothing to move: that is a plain choice.
  const currentBoxId = readiness?.box?.id ?? null
  const onSelectBox = useCallback((b: BoxRow) => {
    if (pid === null) return
    const move = moveConfirm(projectName, currentBoxId, b)
    if (move || stayConfirm(currentBoxId, movingTo, b)) {
      setPickerOpen(false)
      setMoveError(null)
      setRefused(false)
      if (move) setMoveTo(b)
      else setStayOn(b)
      return
    }
    if (b.id !== currentBoxId) boxesApi.setProjectBox(pid, b.id).then(() => refresh()).catch(fail('box'))
  }, [pid, refresh, projectName, currentBoxId, movingTo])

  const confirmStay = useCallback(() => {
    if (pid === null) return
    setMoving(true)
    devtoolsService.cancelMove(pid)
      .then(() => { setStayOn(null); void refresh(); loadMove() })
      .catch(e => { setRefused(isRefusal(e)); setMoveError(extractError(e, 'Could not cancel the move. Please try again.')) })
      .finally(() => setMoving(false))
  }, [pid, refresh, loadMove])

  const confirmMove = useCallback(() => {
    if (!moveTo || pid === null) return
    setMoving(true)
    boxesApi.setProjectBox(pid, moveTo.id)
      .then(() => { setMoveTo(null); void refresh(); loadMove() })
      .catch(e => setMoveError(extractError(e, 'Could not start the move. Please try again.')))
      .finally(() => setMoving(false))
  }, [pid, moveTo, refresh, loadMove])

  const onAdminAction = useCallback((a: BoxAdminAction) => {
    if (workspaceId === null) return
    if (a.kind === 'default') {
      boxesApi.setDefaultBox(workspaceId, a.box.id).then(loadBoxes).catch(fail('box'))
      return
    }
    setPickerOpen(false)
    setMoveError(null)
    setRefused(false)
    setRemoveTarget(a.box)
  }, [workspaceId, loadBoxes])

  const confirmRemove = useCallback(() => {
    if (!removeTarget || workspaceId === null) return
    setMoving(true)
    boxesApi.removeBox(workspaceId, removeTarget.id)
      .then(rest => { setRemoveTarget(null); showRemoved(removeTarget); setBoxes(rest); void refresh() })
      .catch(e => { setRefused(isRefusal(e)); setMoveError(extractError(e, 'Could not remove that worker. Please try again.')) })
      .finally(() => setMoving(false))
  }, [workspaceId, removeTarget, refresh, showRemoved])

  const confirm = moveTo ? moveConfirm(projectName, currentBoxId, moveTo)
    : stayOn ? stayConfirm(currentBoxId, movingTo, stayOn)
    : removeTarget ? { ...removeConfirm(removeTarget), action: 'Remove', danger: true }
    : null
  const shown = useMemo(() => readiness && movingTo !== null
    ? { ...readiness, steps: readiness.steps.map(s => boxStepDuringMove(s, movingTo)) }
    : readiness, [readiness, movingTo])

  const openAddServer = useCallback(() => { setPickerOpen(false); server.open() }, [server])

  const railItem = visible && readiness
    ? <ChecklistRailItem view={ringView(readiness)} open={open} onToggle={open ? closePanel : openPanel} />
    : null

  const picker = (
    <BoxPicker boxes={boxes} currentId={readiness?.box?.id ?? null}
      pending={!!server.pending?.install && !server.pending.connected && server.pending.install.box.id !== currentBoxId}
      actions={boxAdminActions(boxes, currentBoxId, member, admin)}
      open={pickerOpen} onOpenChange={o => { setPickerOpen(o); if (o) loadBoxes() }}
      onSelect={onSelectBox} onAction={onAdminAction} onAddServer={admin ? openAddServer : undefined} />
  )

  const panel = (
    <>
      <ChecklistPanel open={open && visible} readiness={shown} loading={loading} busy={busy} error={error}
        onClose={closePanel} onFinish={closePanel} onGo={go} onAction={onAction}
        onCancelQueued={onCancelQueued} picker={picker}
        connect={inline && (admin
          ? <ConnectInline pending={server.pending} onCopy={server.copy} onNewCommand={server.newCommand} />
          : member && <AskAnAdmin />)} />
      <AddServerModal open={server.modalOpen} pending={server.pending} projectName={projectName}
        onCopy={server.copy} onNewCommand={server.newCommand} onAssign={server.setAssign}
        onCancel={server.cancel} onClose={server.close} />
      <MoveBoxConfirm confirm={confirm} busy={moving} error={moveError} refused={refused}
        onCancel={() => { setMoveTo(null); setRemoveTarget(null); setStayOn(null) }}
        onMove={moveTo ? confirmMove : stayOn ? confirmStay : confirmRemove}
        done={removed.done} onDone={removed.close} />
    </>
  )

  // The chat strip's "Change box": the checklist, open, with the picker already showing.
  const changeBox = useCallback(() => {
    setOpen(true)
    if (projectId !== null) writeFlag(stillOpenKey(projectId))
    setPickerOpen(true)
    loadBoxes()
  }, [loadBoxes, projectId])
  const status = boxStatus(readiness)
  const boxOffline = status === 'offline' ? { onChangeBox: changeBox } : null
  const name = readiness?.box?.name ?? ''
  const boxDot = !readiness || local ? undefined
    : status === 'online' ? { color: 'success.solid', description: `${name} online` }
    : status === 'offline' ? { color: 'warning.solid', description: `${name} offline` }
    : status === 'connecting' ? { color: 'fg.muted', description: `${name} connecting` }
    : { color: 'fg.muted', description: 'No worker connected' }

  return { readiness, railItem, panel, boxOffline, boxDot }
}
