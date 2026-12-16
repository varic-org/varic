import { useSyncExternalStore } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'

// A one-time tip for the Extract tickets button, the first time a workstream chat has a
// finished reply to extract from. A PLAIN BOX in the composer's own flow, above its toolbar:
// not a popover. A popover joins the dismiss/focus stack that menus and dialogs share, and
// in CI it closed "Workstream options" and its Discard dialog under it. In flow, it covers
// nothing and only goes away on "Got it" or a press of the button (R851).
// Per device, like the model pick (pickStore.ts): storage that is unavailable reads as seen,
// so a broken store never nags.
const KEY = 'varic.chat.extractCoachSeen'
const listeners = new Set<() => void>()

function seen(): boolean {
  try { return window.localStorage.getItem(KEY) === '1' } catch { return true }
}

/** Marks the tip seen everywhere it shows (Got it, or pressing Extract tickets). */
export function markExtractTipSeen(): void {
  try { window.localStorage.setItem(KEY, '1') } catch { /* a convenience: nothing to do */ }
  listeners.forEach(fn => fn())
}

function subscribe(fn: () => void) {
  listeners.add(fn)
  return () => { listeners.delete(fn) }
}

export function ExtractCoach({ show }: { show: boolean }) {
  const done = useSyncExternalStore(subscribe, seen, () => true)
  if (!show || done) return null
  return (
    <Flex role="note" aria-label="Turn this chat into work" align="flex-start" gap="12px"
      mx="10px" mt="2px" mb="4px" p="10px 12px" bg="bg.subtle" borderWidth="1px"
      borderStyle="solid" borderColor="border.default" borderRadius="8px">
      <Box flex="1" minW="0">
        <Text fontSize="13px" fontWeight={650} color="fg.default">Turn this chat into work</Text>
        <Text fontSize="12px" color="fg.muted" lineHeight="1.5" mt="2px">
          When the conversation describes what you want built, press Extract tickets. You
          review and edit every ticket before anything runs.
        </Text>
      </Box>
      <Button variant="outline" size="sm" flexShrink={0} onClick={markExtractTipSeen}>Got it</Button>
    </Flex>
  )
}
