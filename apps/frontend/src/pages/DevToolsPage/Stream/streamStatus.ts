import type { Stream } from '../../../services/devtoolsService'

// Status dot color (semantic tokens) from the stream's live state — git-free vocabulary.
// Mirrors the mapping the old StreamList sidebar used, migrated off the colors.* alias.
export function streamDotToken(s: Stream): string {
  if (s.merge_state === 'shipped') return 'success.solid'
  if (s.merge_state === 'shipped_to_branch') return 'status.inProgress.solid'
  if (s.merge_state === 'conflict') return 'danger.solid'
  if (s.running || s.merge_state === 'syncing' || s.merge_state === 'shipping' || s.merge_state === 'delivering') return 'type.backend.solid'
  if (s.behind_count > 0) return 'status.inProgress.solid'
  if (s.ticket_count > 0 && s.done_count === s.ticket_count) return 'success.solid'
  return 'fg.muted'
}

export interface StreamBadge {
  label: string
  color: string
  bg: string
}

// The little pill next to a stream's name (Home cards + stream-pill menu).
export function streamBadge(s: Stream): StreamBadge | null {
  if (s.merge_state === 'shipped') return { label: 'shipped', color: 'success.solid', bg: 'success.subtle' }
  if (s.merge_state === 'shipped_to_branch') return { label: 'on branch', color: 'status.inProgress.solid', bg: 'status.inProgress.subtle' }
  if (s.behind_count > 0) return { label: `behind ·${s.behind_count}`, color: 'warning.solid', bg: 'warning.subtle' }
  return null
}

// A stream in a terminal shipped state — to main ('shipped') or to a branch
// ('shipped_to_branch'). Terminal streams are read-only + dismissible (FB-3).
export function isTerminal(s: Stream): boolean {
  return s.merge_state === 'shipped' || s.merge_state === 'shipped_to_branch'
}

// R133: a workstream on the owner's own branch delivers by pull request, so being behind its
// target does not stop Ship (the server skips the gate for it); Sync stays offered beside it.
export function shipsWhileBehind(s: Stream): boolean {
  return !!s.user_owned_branch && !s.undelivered_count && s.ticket_count > 0 && s.done_count === s.ticket_count
}
