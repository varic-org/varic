import type { TicketRow } from '../../../services/devtoolsService'

/** The board's axis is ticket STATUS (VERTICALS_TO_KNOWLEDGE_PLAN §2.2). */
export type BoardStatus = 'blocked' | 'ready' | 'in_progress' | 'done'

/** Columns, left→right. */
export const BOARD_COLUMNS: BoardStatus[] = ['blocked', 'ready', 'in_progress', 'done']

export const STATUS_LABELS: Record<BoardStatus, string> = {
  blocked:     'Blocked',
  ready:       'Ready',
  in_progress: 'In Progress',
  done:        'Done',
}

/**
 * `queued` has no column of its own: it renders inside In Progress carrying a queued
 * badge. In Ready it would lie about isRunEligible (ready-only), and dropping it would
 * make a real ticket invisible on its board.
 */
export function columnOf(ticket: TicketRow): BoardStatus {
  return ticket.status === 'queued' ? 'in_progress' : ticket.status
}

/**
 * Newest first by created_at. Ids no longer encode ordering (per-lane counters, §2.1),
 * so nothing in the SPA parses or compares them. Rows without created_at (older
 * backends) fall to the end keeping the server's order — sort is stable.
 */
export function sortTickets(ts: TicketRow[]) {
  return [...ts].sort((a, b) => (b.created_at ?? '').localeCompare(a.created_at ?? ''))
}

/** The work is done and committed, but its push or pull request was refused. */
export function deliveryFailed(ticket: TicketRow): boolean {
  return ticket.status === 'done' && ticket.delivery_state === 'failed'
}

/** Where a done ticket's work is, in one sentence. Never claims a delivery the row does not show. */
export function whereTheWorkIs(ticket: TicketRow): string {
  if (ticket.delivery_state === 'pending') return 'The work is committed. Delivery starts when the whole run finishes.'
  if (deliveryFailed(ticket)) return 'The work is committed but was not delivered.'
  if (ticket.pr_url) return 'The work is in the pull request below.'
  if (ticket.runner_branch) return 'The work is on the branch below. No pull request was opened.'
  return 'No pull request was opened.'
}

/** Done, but no reviewer reached a verdict on it. */
export function notReviewed(ticket: TicketRow): boolean {
  return ticket.status === 'done' && !!ticket.review_note
}

export function unreviewedCount(tickets: TicketRow[]): number {
  return tickets.filter(notReviewed).length
}

export function isRunEligible(ticket: TicketRow): boolean {
  return ticket.status === 'ready'
}

/** Stop is for a ticket that is waiting for a runner or has one. */
export function canStop(ticket: TicketRow): boolean {
  return ticket.status === 'queued' || ticket.status === 'in_progress'
}

/**
 * The Stop control's face. `pending` is this window's own click; `stop_requested` is the
 * server's word that the runner has been asked and has not answered, which is what a
 * reload and the board's poll see.
 */
export function stopState(ticket: TicketRow, pending: boolean): { label: string; busy: boolean } {
  const busy = pending || ticket.stop_requested === true
  return { label: busy ? 'Stopping…' : 'Stop', busy }
}

/** The toast for a Run where no ticket queued: the server's own sentence when it gave one, with
 *  the Choose AI that fixes a project with no AI chosen; otherwise the count. */
export function queueRefusal(why: string | undefined, total: number) {
  if (why) return { type: 'error' as const, message: why, harness: /No AI chosen/.test(why) }
  return { type: 'error' as const, message: `Failed to queue ${total} ticket${total === 1 ? '' : 's'}` }
}

/** What the last run used, for the card: its cost when it has one, its turns when it has some. */
export function usage(ticket: TicketRow): { cost: number | null; turns: string | null } | null {
  const cost = ticket.last_cost_usd ?? null
  const turns = ticket.last_turns ?? null
  if (cost == null && turns == null) return null
  return { cost, turns: turns == null ? null : `${cost == null ? '' : '· '}${turns} turns` }
}
