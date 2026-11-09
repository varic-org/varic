import { useEffect, useState } from 'react'
import { Box, SegmentedControl, Skeleton, Tooltip, toaster } from '@varic/ui'
import { setupApi } from '../../../services/devtoolsService/setupApi'
import {
  AUTONOMY_ITEMS, AUTONOMY_LABEL, autonomyAnnounce, autonomyFailed, autonomyHint, autonomyOf,
} from './setupAutonomyCopy'
import type { Autonomy } from '../../../services/devtoolsService/setupTypes'

// Auto / Manual (R439): how much setup asks, in the composer's toolbar so its value is on
// screen next to where the person acts. A quiet setting, not a banner: the accent is only on
// the selected segment. Enabled mid-run — a flip is taken at the next step, and a flip to Auto
// answers the open cards it covers ("Yes (Auto)" in the fold-back). The same control on a box,
// with its tooltip worded for the box.

export function SetupAutonomyControl({ projectId, isLocal, value, loading }: {
  projectId: number
  isLocal: boolean
  /** The project's stored mode, from `/setup/status/`; undefined until it loads. */
  value?: Autonomy
  loading: boolean
}) {
  const [mine, setMine] = useState<Autonomy | null>(null)
  const [said, setSaid] = useState('')
  useEffect(() => { setMine(null) }, [projectId])

  if (value === undefined && mine === null) return <Skeleton width="120px" height="24px" />

  const shown = mine ?? autonomyOf(value)
  const choose = (next: string) => {
    const to = autonomyOf(next)
    if (to === shown) return
    const back = shown
    setMine(to)
    setSaid(autonomyAnnounce(to))
    setupApi.setAutonomy(projectId, to).catch(() => {
      setMine(back)
      setSaid(autonomyAnnounce(back))
      toaster.create({ description: autonomyFailed(to), type: 'error' })
    })
  }

  return (
    <Box display="inline-flex" alignItems="center">
      <Tooltip label={autonomyHint(shown, isLocal)} placement="top">
        <SegmentedControl
          size="sm"
          semantics="radio"
          aria-label={AUTONOMY_LABEL}
          items={AUTONOMY_ITEMS}
          value={shown}
          onChange={choose}
          disabled={loading}
        />
      </Tooltip>
      <Box as="span" role="status" position="absolute" w="1px" h="1px" overflow="hidden"
        clip="rect(0 0 0 0)" whiteSpace="nowrap">
        {said}
      </Box>
    </Box>
  )
}
