// The Claude row where a project CHOOSES how it pays for Claude (subscription or API key).
// Same line as every other identity; what differs is that its one action opens the dialog
// holding both options, and its sentence names the option being spent.
//
// A credential that is saved but not in use never colours or tints this row: nothing is
// spending it, so its trouble is not this row's news.
import { Box, Button, Text } from '@varic/ui'
import { COPY, checkedAt, rowButton, rowSentence, rowState, stateColor } from '../../../components/ClaudeAccess/claudeAccess'
import type { ClaudeSlotView } from '../../../components/ClaudeAccess/claudeAccess'
import type { Connection } from '../../../services/connectionTypes'
import type { IdentitySlotDef } from './catalog'
import { markTone, needsAttention, stampsOf, timeAgo } from './credentialState'
import { RowLine } from './RowLine'
import { RowMenu } from './ConnectionRow'

export interface ClaudeSlotProps {
  def: IdentitySlotDef
  row: Connection | null
  view: ClaudeSlotView
  checking: boolean
  /** This row owns the screen's one solid button. */
  solid: boolean
  focused: boolean
  busy: boolean
  unavailable?: boolean
  error: string
  onCheck: () => void
  onOpen: () => void
  now: number
}

export function ClaudeSlot({
  def, row, view, checking, solid, focused, busy, unavailable, error, onCheck, onOpen, now,
}: ClaudeSlotProps) {
  const locked = busy || Boolean(unavailable)
  const shown = checking ? 'checking' : view.state
  const { error: vendorError, validatedAt } = stampsOf(row)

  const line = (
    <RowLine
      markId={def.key}
      tone={markTone(rowState(shown))}
      title={def.name}
      sentence={rowSentence(view.inUse, shown, { error: vendorError, ago: timeAgo(checkedAt(view.inUse, view.status, validatedAt ?? null), now) })}
      sentenceColor={stateColor(shown, true)}
      focused={focused}
      actions={(
        <>
          <Button variant={solid ? 'solid' : 'outline'} size="sm" disabled={locked} onClick={onOpen}>
            {rowButton(view.state)}
          </Button>
          <RowMenu name={def.name} busy={locked} canCheck={view.door !== 'none'} canRemove={false}
            editLabel={COPY.manageMenu} onCheck={onCheck} onEdit={onOpen} onRemove={onOpen} />
        </>
      )}
    >
      {error && <Text textStyle="caption" color="danger.solid" mt="10px">{error}</Text>}
    </RowLine>
  )

  if (!needsAttention(rowState(view.state))) return line
  return (
    <Box border="1px solid" borderColor="danger.subtle" borderRadius="10px" overflow="hidden" bg="danger.subtle">
      {line}
    </Box>
  )
}
