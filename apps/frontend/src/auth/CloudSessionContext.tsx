import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { devtoolsService } from '../services/devtoolsService'

const HAD_SESSION_KEY = 'varic.hadCloudSession'
const PROBE_TIMEOUT_MS = 4000
const RETRIES = 6  // unanswered probes retried before giving up (~30 s with the timeout)

// Storage is best-effort: a blocked/full Chromium partition throws on the
// `window.localStorage` getter itself, and losing the breadcrumb only costs a nicer
// message — it must never be able to break the gate.
function readHadSession(): boolean {
  try {
    return window.localStorage.getItem(HAD_SESSION_KEY) === '1'
  } catch {
    return false
  }
}

function writeHadSession(v: boolean) {
  try {
    if (v) window.localStorage.setItem(HAD_SESSION_KEY, '1')
    else window.localStorage.removeItem(HAD_SESSION_KEY)
  } catch {
    /* best-effort */
  }
}

export function hadCloudSession(): boolean {
  return readHadSession()
}

export function clearCloudSessionBreadcrumb() {
  writeHadSession(false)
}

// Whether the last resolved probe was an actual 200 from the server. A timeout or
// network error fails closed on the *redirect*, but must never be read as "signed out"
// for breadcrumb purposes — that would false-expire a live session on a slow restart.
let authoritative = false
export function lastProbeWasAuthoritative(): boolean {
  return authoritative
}

// In-flight dedupe only (StrictMode's double mount shares one request). NOT memoized for
// the renderer's lifetime: the gate must be able to re-ask after login/logout.
let inflight: Promise<boolean> | null = null

function probeCloudSession(): Promise<boolean> {
  if (!inflight) {
    const ctrl = new AbortController()
    const timer = setTimeout(() => ctrl.abort(), PROBE_TIMEOUT_MS)
    inflight = devtoolsService
      .cloudSession(ctrl.signal)
      .then(r => {
        authoritative = true
        return r.connected === true
      })
      .catch(() => {
        authoritative = false // abort, network error, non-200 → fail closed, don't judge
        return false
      })
      .then(connected => {
        clearTimeout(timer)
        inflight = null
        if (authoritative && connected) writeHadSession(true)
        return connected
      })
  }
  return inflight
}

interface CloudSession {
  connected: boolean | undefined
  refresh: () => void
  markConnected: (v: boolean) => void
}

const CloudSessionContext = createContext<CloudSession>({
  connected: undefined,
  refresh: () => {},
  markConnected: () => {},
})

// `undefined` while the probe is unresolved — consumers render nothing rather than
// flashing content the gate is about to redirect away from.
export function useCloudSession(): boolean | undefined {
  return useContext(CloudSessionContext).connected
}

// For the two places that change the answer without asking the server again.
export function useCloudSessionControls(): Omit<CloudSession, 'connected'> {
  const { refresh, markConnected } = useContext(CloudSessionContext)
  return { refresh, markConnected }
}

// Generation counter. A probe is only allowed to write the answer if nothing more
// authoritative happened while it was in flight: sign in during the mount probe's
// 4s window and the stale `false` would land AFTER markConnected(true) and bounce
// the user straight back to the login form they just cleared.
let generation = 0

export function CloudSessionProvider({ children }: { children: ReactNode }) {
  const [connected, setConnected] = useState<boolean | undefined>(undefined)

  const markConnected = useCallback((v: boolean) => {
    generation++
    authoritative = true
    writeHadSession(v)
    setConnected(v)
  }, [])

  // The rejection handler is load-bearing: without it any throw leaves `connected`
  // undefined forever, which renders as a permanent "Connecting…".
  //
  // A probe that got no answer (the local service still starting, the cloud slow to confirm
  // the session) says nothing about being signed in, so it is asked again — for up to about
  // half a minute — while the gate shows "Connecting…". Only a real "not connected" (or a
  // service that never answers) sends the person to /login; a cold restart used to.
  const refresh = useCallback(() => {
    const mine = generation
    const apply = (v: boolean) => { if (mine === generation) setConnected(v) }
    const ask = (left: number) => probeCloudSession().then(v => {
      if (v || authoritative || left <= 0) apply(v)
      else window.setTimeout(() => { if (mine === generation) void ask(left - 1) }, 1500)
    }, () => apply(false))
    void ask(RETRIES)
  }, [])

  useEffect(refresh, [refresh])

  return <CloudSessionContext.Provider value={{ connected, refresh, markConnected }}>{children}</CloudSessionContext.Provider>
}
