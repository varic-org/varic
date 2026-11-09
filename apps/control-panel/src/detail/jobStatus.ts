import { colors } from '../design-system'

// RunJob.status is queued | running | done | failed — distinct from the runner
// state machine. Reuse the glance risk/warn palette so the console reads coherently.
export interface JobStatusVisual {
  color: string
  fill: string
  label: string
}

export function jobStatusVisual(status: string): JobStatusVisual {
  switch (status) {
    case 'done':
      return { color: colors.riskOn, fill: colors.riskOnLight, label: 'done' }
    case 'failed':
      return { color: colors.riskOff, fill: colors.riskOffLight, label: 'failed' }
    case 'running':
      return { color: colors.warn, fill: colors.warnLight, label: 'running' }
    default:
      return { color: colors.muted, fill: colors.sectionBg, label: status || 'queued' }
  }
}

export function formatBytes(n: number | null): string {
  if (n === null || n === undefined) return '—'
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / (1024 * 1024)).toFixed(1)} MB`
}
