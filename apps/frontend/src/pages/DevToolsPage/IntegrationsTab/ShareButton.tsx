// Opens "Who can use this", beside the row's kebab, for someone who decides it.
import { Button } from '@varic/ui'
import { SHARE, shareButtonId } from './access'

export function ShareButton({ connId, name, busy, onClick }: {
  connId: number
  name: string
  busy: boolean
  onClick: () => void
}) {
  return (
    <Button variant="outline" size="sm" disabled={busy} onClick={onClick}
      aria-label={`${SHARE} ${name}`} data-share={shareButtonId(connId)}>
      {SHARE}
    </Button>
  )
}
