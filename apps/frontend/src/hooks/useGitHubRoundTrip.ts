// Connect GitHub: open GitHub's consent, then ask until the grant it produced becomes the
// workspace's GitHub (`use-grant`). Consent runs in a popup, or in the system browser from the
// desktop app; that browser hands back through `oauth/finish` and fires `varic-github-finished`.
import { useCallback, useEffect, useRef, useState } from 'react'
import { codeHostService } from '../services/codeHostService'
import type { CodeHost, GrantWait } from '../services/codeHostTypes'
import { githubService } from '../services/githubService'
import { extractError, statusOf } from '../utils/apiError'
import { isCloudWindowHost } from '../utils/runnerStatus'
import { POPUP_BLOCKED, openConsent } from './githubConsent'

const POLL_MS = 3000
const SLOW_POLL_MS = 10000
const FAST_FOR_MS = 30000
const GIVE_UP_MS = 180000
export const GAVE_UP = 'GitHub didn’t come back. Try again.'

export type TripPhase = 'idle' | 'waiting' | 'abandoned'

export interface GitHubRoundTrip {
  phase: TripPhase
  /** What GitHub still waits on while `waiting` (an org admin's approval, a repository pick). */
  detail: string
  error: string
  /** Sign in with GitHub and pick repositories. */
  connect: () => void
  /** GitHub's install page: add repositories or another organization. */
  install: () => void
  cancel: () => void
}

interface Answer { status?: GrantWait; detail?: string }

export function useGitHubRoundTrip(workspaceId: number | undefined, onConnected: (h: CodeHost) => void): GitHubRoundTrip {
  const [phase, setPhase] = useState<TripPhase>('idle')
  const [detail, setDetail] = useState('')
  const [error, setError] = useState('')
  const trip = useRef({ id: '', gen: 0, busy: false, asked: 0 })
  const timer = useRef<ReturnType<typeof setInterval> | null>(null)
  const done = useRef(onConnected)
  done.current = onConnected

  const stop = useCallback(() => {
    if (timer.current) clearInterval(timer.current)
    timer.current = null
  }, [])
  useEffect(() => stop, [stop])

  const ask = useCallback((final = false) => {
    const t = trip.current
    if (!t.id || (t.busy && !final)) return
    const mine = t.gen
    t.busy = true
    t.asked = Date.now()
    codeHostService.useGrant(t.id, workspaceId)
      .then(h => {
        if (trip.current.gen !== mine) return
        stop(); trip.current.id = ''
        setPhase('idle'); setDetail('')
        done.current(h)
      })
      .catch(e => {
        if (trip.current.gen !== mine) return
        const a: Answer = (statusOf(e) === 409 && (e as { response?: { data?: Answer } }).response?.data) || {}
        if (a.status === 'revoked') {
          stop(); trip.current.id = ''
          setPhase('idle'); setError(a.detail ?? '')
          return
        }
        if (a.status && a.status !== 'unset') setDetail(a.detail ?? '')
        if (final) { stop(); trip.current.id = ''; setPhase('abandoned'); setError(GAVE_UP) }
      })
      .finally(() => { t.busy = false })
  }, [workspaceId, stop])

  const begin = useCallback((door: 'url' | 'install_url') => {
    setError(''); setDetail('')
    const mine = ++trip.current.gen
    const cloudWindow = isCloudWindowHost()
    githubService.oauthStart(cloudWindow)
      .then(start => {
        if (trip.current.gen !== mine) return
        const how = openConsent(start[door], {
          openExternal: window.varic?.openExternal?.bind(window.varic),
          open: (u, t, f) => window.open(u, t, f),
          cloudWindow,
        })
        if (how === 'blocked') { setError(POPUP_BLOCKED); return }
        trip.current.id = start.connect_id
        setPhase('waiting')
        stop()
        const opened = Date.now()
        timer.current = setInterval(() => {
          const now = Date.now()
          if (now - opened > GIVE_UP_MS) { stop(); ask(true); return }
          if (now - trip.current.asked >= (now - opened < FAST_FOR_MS ? POLL_MS : SLOW_POLL_MS)) ask()
        }, POLL_MS)
      })
      .catch(e => {
        if (trip.current.gen === mine) setError(extractError(e, 'Couldn’t start the GitHub connection. Try again.'))
      })
  }, [ask, stop])

  // Coming back to the window asks at once, while the trip is still waited on.
  useEffect(() => {
    if (phase !== 'waiting') return
    const onFocus = () => ask()
    const signals = ['focus', 'varic-github-finished']
    signals.forEach(s => window.addEventListener(s, onFocus))
    return () => signals.forEach(s => window.removeEventListener(s, onFocus))
  }, [phase, ask])

  const cancel = useCallback(() => {
    stop()
    trip.current.gen += 1
    trip.current.id = ''
    setPhase('idle'); setDetail(''); setError('')
  }, [stop])

  return {
    phase, detail, error, cancel,
    connect: useCallback(() => begin('url'), [begin]),
    install: useCallback(() => begin('install_url'), [begin]),
  }
}
