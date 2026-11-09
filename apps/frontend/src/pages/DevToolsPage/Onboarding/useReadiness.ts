import { useCallback, useEffect, useRef, useState } from 'react'
import { boxesApi } from '../../../services/devtoolsService/boxesApi'
import type { Readiness } from '../../../services/devtoolsService/boxesApi'

// The checklist's data. Polls at the cadence the SERVER names (`poll_s`), sends the last ETag
// so an unchanged answer is a bodiless 304, and stops while the window is hidden — every open
// cloud project asks this, so a background tab must not.
//
// A local project's checklist comes from the orchestrator. A 409 or 404 (an older one) means
// none: polling stops and `readiness` stays null.

export function useReadiness(projectId: number | null) {
  // Keyed by project: right after a switch, the last project's answer is not this one's.
  const [held, setHeld] = useState<{ id: number | null; body: Readiness | null }>({ id: null, body: null })
  const etag = useRef('')
  const unsupported = useRef(false)
  const pollS = useRef(5)

  const asked = useRef(0)
  const applied = useRef(0)

  const refresh = useCallback((): Promise<void> => {
    if (projectId === null || unsupported.current) return Promise.resolve()
    const n = ++asked.current
    return boxesApi.getReadiness(projectId, etag.current)
      .then(({ body, etag: next }) => {
        // A poll sent before a manual refresh can answer after it: the older answer (the box
        // before a move switched) must not overwrite the newer one.
        if (n < applied.current) return
        applied.current = n
        etag.current = next
        if (body) { pollS.current = body.poll_s; setHeld({ id: projectId, body }) }
      })
      .catch(e => {
        if (e?.response?.status === 409 || e?.response?.status === 404) {
          unsupported.current = true
          setHeld({ id: projectId, body: null })
        }
      })
  }, [projectId])

  useEffect(() => {
    etag.current = ''
    unsupported.current = false
    pollS.current = 5
    setHeld({ id: null, body: null })
    let timer: ReturnType<typeof setTimeout> | undefined
    let alive = true
    let inFlight = false
    const schedule = () => { clearTimeout(timer); timer = setTimeout(tick, pollS.current * 1000) }
    const tick = () => {
      if (!alive || inFlight) return
      if (document.hidden) { schedule(); return }
      inFlight = true
      refresh().finally(() => {
        inFlight = false
        if (alive && !unsupported.current) schedule()
      })
    }
    const onVisible = () => { if (!document.hidden) tick() }
    tick()
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      alive = false
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [refresh])

  return { readiness: held.id === projectId ? held.body : null, refresh }
}
