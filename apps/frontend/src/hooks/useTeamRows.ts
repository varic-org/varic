import { useEffect, useState } from 'react'
import { isAppBackendHost, isCloudWindowHost } from '../utils/runnerStatus'
import { teamState } from '../utils/teamRows'
import type { TeamAnswer, TeamNoun, TeamState, Where } from '../utils/teamRows'

/** Which page this is: the desktop app's own, the hosted page in the app's window, or the web. */
export function hostWhere(): Where {
  return isAppBackendHost() ? 'app' : isCloudWindowHost() ? 'cloudWindow' : 'web'
}

const KIND: Record<TeamNoun, 'agents' | 'aiKeys'> = { agents: 'agents', keys: 'aiKeys' }

/** The team's rows, read from the Varic server through the shell; read again whenever the
 *  person comes back from the hosted side (`onCloudChanged`). `enabled` false (any page but the
 *  app's own) reads nothing. */
export function useTeamRows<R = unknown, D = unknown>(noun: TeamNoun, enabled: boolean): TeamState<R, D> {
  const [answer, setAnswer] = useState<TeamAnswer | null | undefined | 'none'>(undefined)
  useEffect(() => {
    const bridge = window.varic
    if (!enabled || !bridge?.cloudRead) { setAnswer('none'); return }
    let live = true
    const read = () => {
      bridge.cloudRead!(KIND[noun]).then(a => { if (live) setAnswer(a) }, () => { if (live) setAnswer(null) })
    }
    read()
    const off = bridge.onCloudChanged?.(read)
    return () => { live = false; off?.() }
  }, [noun, enabled])
  return teamState<R, D>(answer, noun)
}
