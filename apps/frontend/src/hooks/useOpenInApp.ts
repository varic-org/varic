import { useCallback, useEffect, useRef, useState } from 'react'
import { SETTLE_MS, schemeUrl } from '../utils/openInApp'

export interface OpenInApp {
  /** Fire the scheme. Safe to call again ("try again"): it hides the fallback and restarts
   *  the settle window, so every fire gets its own honest SETTLE_MS of silence. */
  fire: () => void
  /** SETTLE_MS after the LAST fire with the page still here — the moment to reveal the
   *  fallback (see utils/openInApp.ts for why a timer is the only signal there is).
   *  False until the first fire, and false again from each fire until its window elapses. */
  settled: boolean
}

// Does NOT fire on mount. The page decides: the hand-off page fires from its own effect,
// the connect page only on a button press.
// `url`: the app url to fire when it is not the plain `open` one (`connectUrl`).
export function useOpenInApp(query: string, url: string = schemeUrl(query)): OpenInApp {
  const [settled, setSettled] = useState(false)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const fired = useRef(false)

  const arm = useCallback(() => {
    if (timer.current) clearTimeout(timer.current)
    timer.current = setTimeout(() => {
      timer.current = null
      setSettled(true)
    }, SETTLE_MS)
  }, [])

  const fire = useCallback(() => {
    // Assigning location fires the scheme. A browser with no handler does nothing at all.
    window.location.href = url
    fired.current = true
    setSettled(false)
    arm()
  }, [url, arm])

  // THE CLEANUP MUST NOT LOSE A LIVE WINDOW. React.StrictMode (development) simulates an
  // unmount/remount right after mount. The cleanup below used to clear the window the page's
  // arrival fire had just armed — and since the page latches that fire to once per load (so
  // Chrome's "Open varic?" dialog is not shown twice), nothing re-fired, `settled` never
  // flipped, and the Download fallback never appeared in dev (found by the real-browser e2e).
  // So on every (re)mount: if a fire has happened and no window is pending, re-arm the window
  // WITHOUT re-firing the scheme. Production has no simulated remount and never takes this path.
  useEffect(() => {
    if (fired.current && timer.current === null) arm()
    return () => {
      if (timer.current) clearTimeout(timer.current)
      timer.current = null
    }
  }, [arm])

  return { fire, settled }
}
