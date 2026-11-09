// The Models page's shared shapes, MOVED HERE UNCHANGED from SettingsTab/ServerSection.tsx
// when "Your server" left Settings for its own capability tab.
//
// EVERY ONE IS A RE-SKIN OF A COMPONENT THAT ALREADY EXISTS, which is what the approved
// mock's own CSS comments say it is — the first build read the copy out of the mock and
// invented a layout, and that was the whole defect:
//   - the facts box  → ExtensionBridgeSection's status box (`.mbox`)
//   - the list + rows → Harness/HarnessLibrary (`.list` / `.row`)
//   - the dashed footer → the mock's `.addfoot`, including its rule that the dashed edge is
//     suppressed when there is nothing above it

import type { ReactNode } from 'react'
import { Badge, Box, Button, Code, Flex, StatusBadge, Text } from '@varic/ui'
import { EMBEDDING_BADGE, EMBEDDING_ONLY } from '../../ModelPicker/catalog'
import type { ProbeMessage } from './endpointState'

interface FactsBoxProps {
  badge: ReactNode
  children: ReactNode
}

interface AddFootProps {
  /** The mock's `.addfoot.bordered`: the dashed edge marks this as not-a-row, suppressed when
   *  the card has nothing above it. */
  bordered: boolean
  disabled?: boolean
  onClick: () => void
  children: ReactNode
}

// ExtensionBridgeSection's status box: bordered bg.subtle, a state badge on the right, and the
// facts stacked under it.
//
// NO EYEBROW. It said "Your server", and so does the `Group` label directly beneath it and the
// page header above it — three times in one viewport, on a page with exactly one group. The
// eyebrow earned its place in ExtensionBridgeSection, where the box floats above SEVERAL named
// groups and is the only thing saying which one it describes; here it names the page it is on.
// Restore it the day this page grows a second group and the box stops being unambiguous.
export function FactsBox({ badge, children }: FactsBoxProps) {
  return (
    <Box
      border="1px solid"
      borderColor="border.default"
      borderRadius="8px"
      bg="bg.subtle"
      p="12px 16px"
      mb="20px"
    >
      {/* The badge keeps its right edge with nothing on the left — `flex-end`, not a
          space-between over a removed child, which would have parked it in the middle. */}
      <Flex justify="flex-end" align="center" gap="8px">
        {badge}
      </Flex>
      {children}
    </Box>
  )
}

export function FactsLine({ children }: { children: ReactNode }) {
  return <Text fontSize="12px" color="fg.muted" mt="6px" lineHeight="1.5">{children}</Text>
}

// The mock's `.group` + `.glabel`: an uppercase heading over the bordered card, so the card
// is a NAMED group on a page that will hold more than one, not a lone floating box.
export function Group({ label, children }: { label: string; children: ReactNode }) {
  return (
    <Box>
      <Text
        as="h3"
        fontSize="12px"
        fontWeight={700}
        letterSpacing="0.08em"
        textTransform="uppercase"
        color="fg.default"
        mb="8px"
      >
        {label}
      </Text>
      {children}
    </Box>
  )
}

// HarnessLibrary's list card. One border, one radius, rows hairlined inside it.
export function ListCard({ children }: { children: ReactNode }) {
  return (
    <Box border="1px solid" borderColor="border.default" borderRadius="8px" overflow="hidden">
      {children}
    </Box>
  )
}

// The mock's dashed add-footer: full width, left-aligned, muted, 40px floor, and the dashed top
// edge only when rows sit above it.
export function AddFoot({ bordered, disabled, onClick, children }: AddFootProps) {
  return (
    <Button
      variant="ghost"
      width="100%"
      height="auto"
      minHeight="40px"
      px="16px"
      py="10px"
      justifyContent="flex-start"
      gap="8px"
      fontWeight="600"
      color="fg.muted"
      borderTop={bordered ? '1px dashed' : undefined}
      borderTopColor={bordered ? 'border.default' : undefined}
      borderRadius="0"
      disabled={disabled}
      onClick={onClick}
    >
      <Text textStyle="bodySmall" fontWeight="600">{children}</Text>
    </Button>
  )
}

export function ProbeLine({ message }: { message: ProbeMessage }) {
  const failed = message.tone === 'error'
  return (
    <Box
      mt="12px"
      p="10px 14px"
      borderRadius="6px"
      bg={failed ? 'danger.subtle' : 'success.subtle'}
      border="1px solid"
      borderColor={failed ? 'danger.solid' : 'success.solid'}
      role={failed ? 'alert' : 'status'}
    >
      <Text textStyle="bodySmall" color={failed ? 'danger.solid' : 'fg.default'} lineHeight="1.5">
        {message.text}
      </Text>
    </Box>
  )
}

// HarnessLibrary's row: the text block left, the badge cluster right, a hairline between rows.
// No lifecycle here — the server already has the model loaded — so it is a plain row, not a
// state machine (the mock says exactly this above its own `serverRow`).
//
// A BADGE EXISTS TO CONTRAST, and "On your server" was on every row, under a heading that
// already said it — a constant painted as if it were information, which is how the one row
// that IS different went unmarked. So the badge now appears only on the rows that differ, and
// what it says is the only thing about a row here that changes what you can do with it.
//
// The embedding row follows the picker's two rules verbatim (`ModelPicker/index.tsx:98-108`):
// SHOWN, never hidden — someone seeing three models in `ollama list` and two here learns
// nothing and concludes varic is broken — and with NO call to action under it, because it is
// the one reason with no remedy. The words are the picker's own constants, imported rather
// than re-typed, so the same model cannot be explained two ways on two screens.
export function ModelRow(
  { id, name = id, first, embedding, chip, onTest, testing }: {
    id: string; first: boolean; embedding: boolean
    /** How it reads ("Qwen3.6-35B"); the full id rides as its tooltip. */
    name?: string
    /** Its stored Test server result (D2). */
    chip?: { label: string; tone: 'success' | 'danger' | 'warning' | 'neutral' } | null
    /** Test this model on the saved connection; absent where it cannot be tested now. */
    onTest?: () => void
    testing?: boolean
  },
) {
  return (
    <Flex
      align="flex-start"
      gap="14px"
      p="12px 16px"
      borderTop={first ? undefined : '1px solid'}
      borderTopColor={first ? undefined : 'border.subtle'}
    >
      <Box flex="1" minW="0">
        <Code textStyle="codeSmall" color={embedding ? 'fg.muted' : 'fg.default'} title={id}>{name}</Code>
        {embedding && (
          // The full reason, under the id. The picker appends the full stop the same way —
          // EMBEDDING_ONLY is a sentence that deliberately does not carry one.
          <Text textStyle="bodySmall" color="fg.muted" mt="4px" lineHeight="1.5">
            {EMBEDDING_ONLY}.
          </Text>
        )}
      </Box>
      {(embedding || chip || onTest) && (
        <Flex flexShrink="0" align="center" gap="8px">
          {embedding && <Badge tone="neutral">{EMBEDDING_BADGE}</Badge>}
          {!embedding && chip && <StatusBadge label={chip.label} tone={chip.tone} />}
          {!embedding && onTest && (
            <Button variant="outline" size="sm" onClick={onTest} disabled={testing}>
              {chip && chip.label !== 'Not tested' ? 'Test again' : 'Test'}
            </Button>
          )}
        </Flex>
      )}
    </Flex>
  )
}
