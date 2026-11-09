import { formatCost } from '../../ChatTab/messages'
export const cost = (v: number | null) => v === null ? '—' : formatCost(v) || '$0.00'
export const compact = (v: number | null) => v === null ? '—' : new Intl.NumberFormat([], { notation: 'compact', maximumFractionDigits: 1 }).format(v)
export const day = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString([], { month: 'short', day: 'numeric' })
export const duration = (ms: number | null) => ms === null ? '—' : ms < 1000 ? `${Math.round(ms)}ms` : ms < 60000 ? `${(ms / 1000).toFixed(1)}s` : `${Math.round(ms / 60000)}m`
