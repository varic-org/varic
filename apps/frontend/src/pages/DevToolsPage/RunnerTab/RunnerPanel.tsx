import { useState, useEffect, useCallback } from 'react'
import { Box, Flex, Text, Button, Badge, Code, Link } from '@varic/ui'
import { devtoolsService } from '../../../services'
import { useDebugDrawer } from '../../../design-system/components/DebugDrawerContext'
import { Spinner } from '../../../design-system/components/Spinner'
import type { Project, RunnerInstanceOut } from '../../../services/devtoolsService'
import {
  isLocalDesktopRunner, normalizeLocalRunner, runnerTone,
  heartbeatAgeSeconds, formatAge,
} from '../../../utils/runnerStatus'
import { extractError } from '../../../utils/apiError'

// Where the cloud "View logs" entry point lands (the ops console / fleet log view). A
// deployment's own address, so it comes from the build env; unset = the link is not shown.
const CONTROL_PANEL_URL = ((import.meta.env.VITE_CONTROL_PANEL_URL as string | undefined) || '').replace(/\/+$/, '')

interface RunnerPanelProps {
  projectId: number
}

type ControlAction = 'start' | 'stop' | 'restart'

// Per-project Runner panel — renders in BOTH web and desktop (apps/frontend is the
// shared DevTools UI). Status source is abstracted in runnerStatus.ts: cloud reads the
// Django endpoint (polled), local reads the live Electron supervisor snapshot (pushed).
export default function RunnerPanel({ projectId }: RunnerPanelProps) {
  const [project, setProject] = useState<Project | null>(null)
  const [status, setStatus] = useState<RunnerInstanceOut | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [now, setNow] = useState(() => Date.now())
  const [busy, setBusy] = useState<ControlAction | 'retry' | null>(null)
  const [controlError, setControlError] = useState<string | null>(null)
  const { toggle: toggleDebug } = useDebugDrawer()

  const isLocal = isLocalDesktopRunner(project?.execution_mode)

  // Resolve the project (repo / branch / execution mode) once.
  useEffect(() => {
    let active = true
    devtoolsService.getProject(projectId)
      .then(p => { if (active) setProject(p) })
      .catch(() => { if (active) setError('Could not load this project.') })
    return () => { active = false }
  }, [projectId])

  // Status source — chosen once the project (hence execution mode) is known.
  useEffect(() => {
    if (!project) return
    let cancelled = false

    if (isLocalDesktopRunner(project.execution_mode)) {
      const m = window.varic
      if (!m) return
      const apply = (snap: RunnerSnapshot) => {
        if (cancelled) return
        setStatus(normalizeLocalRunner(snap.runners[String(projectId)]))
        setLoading(false)
      }
      m.status().then(apply).catch(() => { if (!cancelled) setLoading(false) })
      const off = m.onStatus(apply)
      return () => { cancelled = true; off() }
    }

    // Cloud: poll the backend.
    const fetchStatus = () => {
      devtoolsService.getRunnerStatus(projectId)
        .then(s => { if (!cancelled) { setStatus(s); setNow(Date.now()) } })
        .catch(() => { /* transient — keep the last good status */ })
        .finally(() => { if (!cancelled) setLoading(false) })
    }
    fetchStatus()
    const id = setInterval(fetchStatus, 10000)
    return () => { cancelled = true; clearInterval(id) }
  }, [project, projectId])

  // Tick for the heartbeat-age label (cloud only needs it, but it's cheap).
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 10000)
    return () => clearInterval(id)
  }, [])

  // Cloud control goes to the backend, which writes the durable override; local control
  // goes to the Electron supervisor on this machine. Same three words, two machines.
  const runCloudControl = useCallback((action: ControlAction) => {
    setBusy(action)
    setControlError(null)
    const call =
      action === 'stop'
        ? devtoolsService.stopRunner
        : action === 'start'
          ? devtoolsService.startRunner
          : devtoolsService.restartRunner
    call(projectId)
      .then(setStatus)
      .catch(err => setControlError(extractError(err)))
      .finally(() => setBusy(null))
  }, [projectId])

  const runControl = useCallback((action: ControlAction) => {
    const m = window.varic
    if (!m) return
    setBusy(action)
    setControlError(null)
    m.runnerControl(projectId, action)
      .then(res => { if (!res.ok) setControlError(res.error || `Could not ${action} it.`) })
      .catch(() => setControlError(`Could not ${action} it.`))
      .finally(() => setBusy(null))
  }, [projectId])

  const handleRetry = useCallback(() => {
    setBusy('retry')
    setControlError(null)
    devtoolsService.retryRunner(projectId)
      .then(setStatus)
      .catch(err => setControlError(extractError(err)))
      .finally(() => setBusy(null))
  }, [projectId])

  const repo = project?.github_repo || '—'
  const branch = project?.default_branch || '—'
  const modeLabel = isLocal ? 'Local' : 'Cloud'

  const age = status ? heartbeatAgeSeconds(status.last_status_at, now) : null
  const view = status ? runnerTone(status, age) : null
  const isUp = !!status?.up
  // state-based (not label-string) so a copy-edit to the label can't silently break controls.
  const isStarting = status?.state === 'provisioning'
  const heartbeat = isLocal ? (isUp ? 'live' : '—') : formatAge(age)
  const activity = status?.activity || (isUp ? 'Idle' : '—')

  return (
    <Box
      border="1px solid"
      borderColor="border.default"
      borderRadius="8px"
      p="14px 16px"
      bg="bg.subtle"
      display="flex"
      flexDirection="column"
      gap="10px"
    >
      <Flex alignItems="center" justifyContent="space-between" gap="10px">
        <Text textStyle="caption" fontSize="11px" color="fg.muted" textTransform="uppercase" letterSpacing="0.06em">
          Worker
        </Text>
        <Badge tone={isLocal ? 'success' : 'info'} variant="subtle" size="sm" shape="pill">
          {modeLabel}
        </Badge>
      </Flex>

      {loading ? (
        <Flex align="center" gap="8px">
          <Spinner />
          <Text textStyle="bodySmall" color="fg.muted">Checking your worker…</Text>
        </Flex>
      ) : error ? (
        <Text textStyle="caption" fontSize="12px" color="danger.solid">{error}</Text>
      ) : status && view ? (
        <>
          {/* Status */}
          <Flex alignItems="center" gap="10px" flexWrap="wrap">
            <Text textStyle="caption" fontSize="12px" color="fg.muted" flexShrink={0} minWidth="92px">
              Status
            </Text>
            <Box width="8px" height="8px" borderRadius="50%" bg={view.dot} flexShrink={0} aria-hidden="true" />
            <Badge tone={view.tone} variant="subtle" size="sm" shape="pill">
              {status.status_label}
            </Badge>
            <Text textStyle="caption" fontSize="11px" color="fg.muted">{activity}</Text>
          </Flex>

          {/* Heartbeat */}
          <Flex alignItems="center" gap="10px" flexWrap="wrap">
            <Text textStyle="caption" fontSize="12px" color="fg.muted" flexShrink={0} minWidth="92px">
              Last heartbeat
            </Text>
            <Text textStyle="caption" fontSize="12px" color="fg.default">{heartbeat}</Text>
          </Flex>

          {/* Bound repo + branch */}
          <Flex alignItems="center" gap="10px" flexWrap="wrap">
            <Text textStyle="caption" fontSize="12px" color="fg.muted" flexShrink={0} minWidth="92px">
              Repository
            </Text>
            <Code textStyle="code" fontSize="12px" color="fg.default" wordBreak="break-all">{repo}</Code>
          </Flex>
          <Flex alignItems="center" gap="10px" flexWrap="wrap">
            <Text textStyle="caption" fontSize="12px" color="fg.muted" flexShrink={0} minWidth="92px">
              Branch
            </Text>
            <Code textStyle="code" fontSize="12px" color="fg.default">{branch}</Code>
          </Flex>

          {status.last_error && (
            <Text textStyle="caption" fontSize="11px" color="fg.muted" wordBreak="break-word" title={status.last_error}>
              {status.last_error.length > 160 ? `${status.last_error.slice(0, 160)}…` : status.last_error}
            </Text>
          )}

          {/* Controls */}
          <Flex alignItems="center" gap="8px" flexWrap="wrap" mt="2px">
            {isLocal ? (
              <>
                <Button variant="outline" size="sm" onClick={() => runControl('start')}
                  disabled={busy !== null || isUp || isStarting}>
                  {busy === 'start' ? 'Starting…' : 'Start'}
                </Button>
                <Button variant="outline" size="sm" onClick={() => runControl('stop')}
                  disabled={busy !== null || (!isUp && !isStarting)}>
                  {busy === 'stop' ? 'Stopping…' : 'Stop'}
                </Button>
                <Button variant="outline" size="sm" onClick={() => runControl('restart')}
                  disabled={busy !== null || (!isUp && !isStarting)}>
                  {busy === 'restart' ? 'Restarting…' : 'Restart'}
                </Button>
              </>
            ) : (
              <>
                {status.override === 'stopped' ? (
                  <Button variant="outline" size="sm" onClick={() => runCloudControl('start')}
                    disabled={busy !== null}>
                    {busy === 'start' ? 'Starting…' : 'Start'}
                  </Button>
                ) : status.desired === 'up' ? (
                  <>
                    <Button variant="outline" size="sm" onClick={() => runCloudControl('stop')}
                      disabled={busy !== null}>
                      {busy === 'stop' ? 'Stopping…' : 'Stop'}
                    </Button>
                    <Button variant="outline" size="sm" onClick={() => runCloudControl('restart')}
                      disabled={busy !== null || !isUp}>
                      {busy === 'restart' ? 'Restarting…' : 'Restart'}
                    </Button>
                  </>
                ) : null}
                {status.can_retry && (
                  <Button variant="outline" size="sm" onClick={handleRetry} disabled={busy !== null}>
                    {busy === 'retry' ? 'Retrying…' : 'Retry'}
                  </Button>
                )}
              </>
            )}

            {isLocal ? (
              <Button variant="ghost" size="sm" onClick={toggleDebug}>
                View logs
              </Button>
            ) : !CONTROL_PANEL_URL ? null : window.varic ? (
              <Button variant="ghost" size="sm" onClick={() => window.varic?.openExternal(CONTROL_PANEL_URL)}>
                View logs ↗
              </Button>
            ) : (
              <Link href={CONTROL_PANEL_URL} target="_blank" rel="noreferrer" textStyle="bodySmall">
                View logs ↗
              </Link>
            )}
          </Flex>

          {/* 6.4 — cloud has no start/stop by design: the fleet keeps the runner at its
              desired state, so a manual Stop would be undone within a minute. Say that
              in the user's language instead of leaving the missing buttons unexplained. */}
          {!isLocal && (
            <Text textStyle="caption" fontSize="11px" color="fg.muted">
              Managed automatically — your worker starts, restarts and recovers this project’s work on its own, so there are no start or stop controls.
            </Text>
          )}

          {controlError && (
            <Text textStyle="caption" fontSize="11px" color="danger.solid">{controlError}</Text>
          )}
        </>
      ) : null}
    </Box>
  )
}
