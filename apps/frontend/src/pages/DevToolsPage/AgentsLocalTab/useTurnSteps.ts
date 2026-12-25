import { useEffect, useRef, useState } from 'react'
import { agentsLocalService as service } from '../../../services/agentsLocalService'
import type { AgentStep, AgentSteps, AgentTurn } from '../../../services/agentsLocalTypes'
import { streamTurn } from '../../../services/agentsStream'
import { extractError } from '../../../utils/apiError'
import { isActive, pollTurn } from './turnPolling'
import { peek, remember } from './agentsCache'

type Settled = { turn: AgentTurn; steps: AgentStep[] }

export function useTurnSteps(turnId: number | null, onSettled: () => void) {
  const settledRef = useRef(onSettled)
  settledRef.current = onSettled
  const kept = turnId === null ? undefined : peek<Settled>(`steps:${turnId}`)
  const [turn, setTurn] = useState<AgentTurn | null>(kept?.turn ?? null)
  const [steps, setSteps] = useState<AgentStep[]>(kept?.steps ?? [])
  const [live, setLive] = useState('')
  const [error, setError] = useState('')
  // Set when the turn turns hidden from this reader mid-run: its steps and live text go.
  const [hiddenBy, setHiddenBy] = useState<string[]>([])
  useEffect(() => {
    const done = turnId === null ? undefined : peek<Settled>(`steps:${turnId}`)
    setTurn(done?.turn ?? null)
    setSteps(done?.steps ?? [])
    setLive('')
    setError('')
    setHiddenBy([])
    if (turnId === null || done) return
    // Merged here, not in a state updater: React may run that after `done` has cached the turn.
    let got: AgentStep[] = []
    const merge = (batch: AgentStep[]) => {
      const bySeq = new Map(got.map(step => [step.seq, step]))
      batch.forEach(step => bySeq.set(step.seq, step))
      got = [...bySeq.values()].sort((a, b) => a.seq - b.seq)
      setSteps(got)
    }
    const take = (page: AgentSteps) => {
      if (!page.hidden_by?.length) { merge(page.steps); return }
      got = []
      setSteps([])
      setLive('')
      setHiddenBy(page.hidden_by)
    }
    let stop = streamTurn(turnId, 0, {
      steps: page => { take(page); setError('') },
      live: setLive,
      done: detail => {
        setTurn(detail)
        setLive('')
        if (!isActive(detail.status)) remember(`steps:${turnId}`, { turn: detail, steps: got })
        settledRef.current()
      },
      error: () => {
        setLive('')
        stop = pollTurn(turnId, service, {
          batch: (batch, detail) => { take(batch); setTurn(detail); setError('') },
          error: e => setError(extractError(e, 'Could not load turn steps. Retrying…')),
          settled: () => settledRef.current(),
        }, next => {
          const timer = window.setTimeout(next, 1000)
          return () => window.clearTimeout(timer)
        })
      },
    })
    return () => stop()
  }, [turnId])
  const mine = turn?.id === turnId
  return { turn: mine ? turn : null, steps, live, error, hiddenBy }
}
