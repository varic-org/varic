import { StatusBadge as UIStatusBadge } from '@varic/ui'
import type { BadgeTone } from '@varic/ui'

type TicketStatus = 'ready' | 'queued' | 'in_progress' | 'done' | 'blocked'

const STATUS_TONE: Record<TicketStatus, BadgeTone> = {
  ready:       'accent',
  queued:      'info',
  in_progress: 'inProgress',
  done:        'success',
  blocked:     'danger',
}

const STATUS_LABEL: Record<TicketStatus, string> = {
  ready:       'ready',
  queued:      'queued',
  in_progress: 'in progress',
  done:        'done',
  blocked:     'blocked',
}

export default function StatusBadge({ status }: { status: string }) {
  const s = status as TicketStatus
  return <UIStatusBadge tone={STATUS_TONE[s] ?? 'neutral'} label={STATUS_LABEL[s] ?? status} />
}
