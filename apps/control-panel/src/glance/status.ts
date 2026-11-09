import { colors } from '../design-system'

export type StatusKey = 'up' | 'starting' | 'waiting' | 'stale' | 'failed' | 'retrying' | 'stood_down'

export interface StatusVisual {
  glyph: string
  color: string
  fill: string
}

const VISUALS: Record<StatusKey, StatusVisual> = {
  up:       { glyph: '●', color: colors.riskOn, fill: colors.riskOnLight },
  starting: { glyph: '◐', color: colors.warn,   fill: colors.warnLight },
  waiting:  { glyph: '◌', color: colors.warn,   fill: colors.warnLight },
  stale:    { glyph: '◑', color: colors.warn,   fill: colors.warnLight },
  failed:   { glyph: '✕', color: colors.riskOff, fill: colors.riskOffLight },
  retrying: { glyph: '↻', color: colors.riskOff, fill: colors.riskOffLight },
  // Deliberately off, so muted rather than amber: an operator scanning for colour
  // should not be pulled towards a runner nobody asked to be running.
  stood_down: { glyph: '○', color: colors.muted, fill: colors.border },
}

export function statusVisual(key: StatusKey): StatusVisual {
  return VISUALS[key]
}

export function heartbeatAgeSeconds(lastStatusAt: string | null, now: number): number | null {
  if (!lastStatusAt) return null
  return Math.max(0, Math.floor((now - new Date(lastStatusAt).getTime()) / 1000))
}

export function formatAge(seconds: number | null): string {
  if (seconds === null) return 'never'
  if (seconds < 60) return `${seconds}s ago`
  const m = Math.floor(seconds / 60)
  const s = seconds % 60
  return `${m}m ${s}s ago`
}
