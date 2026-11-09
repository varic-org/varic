/** Words and numbers a run row shows: relative time, duration, status label, and
 *  the trigger chip derived from a saved definition.
 */
import type { WorkflowDef } from '../../../services/workflowService'
import { TRIGGER_OPTIONS } from './workflowRunInputs'
import { pointerStatusLabel } from './workflowPointer'

// relative time + duration helpers for run rows
export function relTime(iso: string | null | undefined): string {
  if (!iso) return ''
  const t = Date.parse(iso); if (Number.isNaN(t)) return ''
  const s = Math.max(0, Math.floor((Date.now() - t) / 1000))
  if (s < 60) return `${s}s ago`
  const m = Math.floor(s / 60); if (m < 60) return `${m} min ago`
  const h = Math.floor(m / 60); if (h < 24) return `${h} h ago`
  return `${Math.floor(h / 24)} d ago`
}
export function durationOf(a: string | null | undefined, b: string | null | undefined): string {
  if (!a || !b) return ''
  const ms = Date.parse(b) - Date.parse(a); if (Number.isNaN(ms) || ms < 0) return ''
  if (ms < 1000) return `${ms} ms`
  const s = ms / 1000; return s < 60 ? `${s.toFixed(1)}s` : `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`
}
// listing TRIGGER chip derived from the workflow's trigger node config.
// `sentry` / `comment` are no longer OFFERED (nothing ever dispatched them), but a
// workflow saved before they were dropped still has to render with its own name.
export function triggerChip(def: WorkflowDef): { ic: string; label: string } {
  const t = def.nodes.find(n => n.type === 'trigger')
  // A saved definition nests the builder's cfg under `config.cfg` (the backend's own
  // `_trigger_key` reads it there) — reading `config.trigger` found undefined on EVERY
  // saved workflow, so this column fell through to its 'Manual' default and reported
  // the wrong trigger for every row, including the pr.opened ones that fire on their
  // own. Same tolerant read as `workflowNeedsPr`: nested first, then flat.
  const tc = (t?.config ?? {}) as Record<string, unknown>
  const tInner = (tc.cfg && typeof tc.cfg === 'object' ? tc.cfg : {}) as Record<string, unknown>
  const kind = String(tInner.trigger ?? tc.trigger
    ?? TRIGGER_OPTIONS.find(o => o.sub === String(tInner.sub ?? tc.sub ?? ''))?.key ?? '')
  if (kind === 'cron') return { ic: '⏰', label: 'Cron' }
  if (kind === 'sentry') return { ic: '🔴', label: 'Sentry' }
  if (kind === 'manual.pr') return { ic: '▶', label: 'Manual · PR' }
  if (kind === 'slack.mention') return { ic: '💬', label: 'Slack' }
  // Adding a key to TRIGGER_OPTIONS is NOT enough to make it render here — this chain is a
  // second, independent map, and an unknown key silently reads as 'Manual'. Caught only by
  // opening the page: "Varic Pointer" shipped showing a Manual trigger it does not have,
  // which is the same defect the comment above this function already records once.
  if (kind === 'extension.build') return { ic: '🎯', label: 'Extension' }
  if (kind.startsWith('pr.') || kind === 'comment') return { ic: '🐙', label: 'GitHub' }
  return { ic: '▶', label: 'Manual' }
}

// ─── list view ────────────────────────────────────────────────────────────────
// `pointer` = this run belongs to the built-in "Extension builds" workflow, whose only
// park is a machine park (await_tickets) — bare "Waiting" would read as waiting-for-you.
// An option on the ONE label function, not a new status: the run panel and every color
// map keep reading the raw status untouched.
export function statusLabel(s: string, opts?: { pointer?: boolean }): string {
  if (opts?.pointer) {
    const over = pointerStatusLabel(s)
    if (over !== null) return over
  }
  switch (s) {
    case 'awaiting_approval': return 'Waiting'
    case 'done': return 'Succeeded'
    case 'handled': return 'Handled'
    case 'failed': return 'Failed'
    case 'cancelled': return 'Stopped'
    default: return s.charAt(0).toUpperCase() + s.slice(1)
  }
}

// non-terminal run statuses that justify auto-polling
export function isLiveStatus(s: string): boolean {
  return s === 'running' || s === 'awaiting_approval'
}
