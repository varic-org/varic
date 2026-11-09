import { Badge } from '@varic/ui'
import type { BadgeTone } from '@varic/ui'

type TicketType = 'backend' | 'frontend' | 'fullstack'

const TYPE_TONE: Record<TicketType, BadgeTone> = {
  backend:   'backend',
  frontend:  'frontend',
  fullstack: 'fullstack',
}

export default function TypeBadge({ type }: { type: string }) {
  const tone = TYPE_TONE[type as TicketType] ?? 'neutral'
  return (
    <Badge tone={tone} variant="subtle" size="sm" shape="pill">
      {type}
    </Badge>
  )
}
