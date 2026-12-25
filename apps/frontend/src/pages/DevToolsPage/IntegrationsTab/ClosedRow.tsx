// A connection this person may not use. It is still listed, by name and kind, so they know
// it exists and whom to ask; it says nothing else and offers nothing, because every action
// on it would be refused.
import { Box } from '@varic/ui'
import { Lock } from '@varic/ui/icons'
import type { Connection } from '../../../services/connectionTypes'
import { CLOSED_SENTENCE, closedMark, closedType } from './access'
import { RowLine } from './RowLine'

export function ClosedRow({ row }: { row: Connection }) {
  const focused = new URLSearchParams(window.location.search).get('conn') === String(row.id)
  return (
    <RowLine
      markId={closedMark(row)}
      tone="muted"
      title={row.name}
      type={closedType(row)}
      sentence={CLOSED_SENTENCE}
      sentenceColor="fg.muted"
      focused={focused}
      quiet
      actions={<Box as="span" color="fg.muted" lineHeight="0" aria-hidden="true"><Lock size={14} /></Box>}
    />
  )
}
