// What a provider row expands into while a credential is on its way in: the sign-in hint,
// the paste field, and a failed attempt. Moved out of Row so the "how this project pays for
// Claude" choice draws the SAME paste field under its own words — one implementation of a
// secret field, two callers.
//
// Presentational: every word is handed in, so a caller cannot change another caller's copy.
import type { ReactNode } from 'react'
import { Box, Button, Flex, PasswordInput, Text } from '@varic/ui'

/** Row sits its lanes 12px in from the card's edge; a caller with its own indent passes none. */
const INSET = { pl: '12px', pr: '12px', pb: '12px' }

export function ConnectingLane({ inset, children }: { inset?: boolean; children: ReactNode }) {
  return (
    <Box {...(inset ? INSET : {})}>
      <Text textStyle="caption" color="fg.muted">{children}</Text>
    </Box>
  )
}

export interface PasteLaneProps {
  inset?: boolean
  /** The line above the field: where the value comes from. */
  instruction: ReactNode
  toggleLabel: string
  placeholder: string
  value: string
  invalid: boolean
  autoFocus?: boolean
  disabled?: boolean
  saving: boolean
  saveLabel: string
  savingLabel?: string
  saveVariant?: 'outline' | 'solid'
  /** The line under the field: a caption, a rejection, or an offer. */
  caption: ReactNode
  onChange: (value: string) => void
  onSave: () => void
}

export function PasteLane({
  inset, instruction, toggleLabel, placeholder, value, invalid, autoFocus, disabled, saving,
  saveLabel, savingLabel = 'Saving…', saveVariant = 'outline', caption, onChange, onSave,
}: PasteLaneProps) {
  return (
    <Flex direction="column" gap="8px" {...(inset ? INSET : {})}>
      <Text textStyle="caption" color="fg.muted">{instruction}</Text>
      <Flex gap="8px" align="center" wrap="wrap">
        <Box flex="1" minW="220px">
          <PasswordInput
            toggleLabel={toggleLabel}
            placeholder={placeholder}
            value={value}
            invalid={invalid}
            autoFocus={autoFocus}
            disabled={disabled || saving}
            onChange={(e) => onChange(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') onSave() }}
          />
        </Box>
        <Button
          variant={saveVariant}
          size="sm"
          bg={saveVariant === 'outline' ? 'bg.surface' : undefined}
          disabled={disabled || saving}
          loading={saving}
          loadingText={savingLabel}
          onClick={onSave}
        >
          {saveLabel}
        </Button>
      </Flex>
      {caption}
    </Flex>
  )
}

export interface FailedLaneProps {
  inset?: boolean
  error: ReactNode
  /** Absent ⇒ no one-click path here, so no retry is drawn. */
  onRetry?: () => void
  retryDisabled?: boolean
  onPaste?: () => void
  pasteDisabled?: boolean
}

export function FailedLane({ inset, error, onRetry, retryDisabled, onPaste, pasteDisabled }: FailedLaneProps) {
  return (
    <Flex direction="column" gap="8px" {...(inset ? INSET : {})}>
      <Text role="alert" textStyle="caption" color="fg.muted">{error}</Text>
      <Flex gap="10px" align="center" wrap="wrap">
        {onRetry && (
          <Button variant="outline" size="sm" bg="bg.surface" disabled={retryDisabled} onClick={onRetry}>
            Try again
          </Button>
        )}
        {onPaste && (
          <Button variant="ghost" size="sm" color="accent.solid" disabled={pasteDisabled} onClick={onPaste}>
            Paste a token instead
          </Button>
        )}
      </Flex>
    </Flex>
  )
}
