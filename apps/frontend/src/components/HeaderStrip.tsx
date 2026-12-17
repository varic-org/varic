import { Box, Button, Flex, Text } from '@varic/ui'
import { TriangleAlert } from '@varic/ui/icons'

// The strip under the header for something every page must say until it is fixed (a worker
// or this app behind its server). `danger` for "may fail", `warning` otherwise. "Later" is the
// caller's: it decides how long the strip stays away. `busy`: the action was pressed and has not
// answered yet (an update installing).
export function HeaderStrip({ tone, text, onLater, action }: {
  tone: 'danger' | 'warning'
  text: string
  onLater: () => void
  action?: { label: string; onClick: () => void; busy?: boolean } | null
}) {
  return (
    <Flex
      role="status" aria-live="polite"
      align="center" gap="10px" px="28px" py="6px"
      bg={`${tone}.subtle`} borderBottom="1px solid" borderColor={`${tone}.solid`}
    >
      <Box as="span" display="flex" color={`${tone}.solid`} flexShrink="0" aria-hidden="true">
        <TriangleAlert size={15} />
      </Box>
      <Text textStyle="bodySmall" color="fg.default" flex="1" minW="0">{text}</Text>
      <Flex gap="8px" flexShrink={0}>
        <Button variant="ghost" size="sm" onClick={onLater}>Later</Button>
        {action && (
          <Button variant="solid" size="sm" onClick={action.onClick} disabled={action.busy}>
            {action.busy ? 'Installing…' : action.label}
          </Button>
        )}
      </Flex>
    </Flex>
  )
}

/** "Later" for this session, keyed so it returns when what it is about changes. */
export function laterGet(slot: string): string | null {
  try { return sessionStorage.getItem(slot) } catch { return null }
}

export function laterSet(slot: string, key: string): void {
  try { sessionStorage.setItem(slot, key) } catch { /* private window: this page only */ }
}
