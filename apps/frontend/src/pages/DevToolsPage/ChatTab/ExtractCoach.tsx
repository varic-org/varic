import { useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Popover, Text } from '@varic/ui'

// A one-time tip on the Extract tickets button, the first time a workstream chat has a
// finished reply to extract from. Per device, like the model pick (pickStore.ts): storage
// that is unavailable reads as seen, so a broken store never nags.
const KEY = 'varic.chat.extractCoachSeen'

function seenBefore(): boolean {
  try { return window.localStorage.getItem(KEY) === '1' } catch { return true }
}

function markSeen(): void {
  try { window.localStorage.setItem(KEY, '1') } catch { /* a convenience: nothing to do */ }
}

export function ExtractCoach({ show, children }: { show: boolean; children: ReactNode }) {
  const [seen, setSeen] = useState(seenBefore)
  const dismiss = () => { markSeen(); setSeen(true) }
  return (
    <Popover open={show && !seen} onOpenChange={e => { if (!e.open) dismiss() }}
      autoFocus={false} positioning={{ placement: 'top-end' }}>
      <Popover.Anchor display="inline-flex">{children}</Popover.Anchor>
      <Popover.Content p="12px 14px" width="268px" bg="bg.surface" borderWidth="1px"
        borderStyle="solid" borderColor="border.default" borderRadius="10px"
        aria-label="Turn this chat into work">
        <Text fontSize="13px" fontWeight={650} color="fg.default">Turn this chat into work</Text>
        <Text fontSize="12px" color="fg.muted" lineHeight="1.5" mt="4px">
          When the conversation describes what you want built, press Extract tickets. You
          review and edit every ticket before anything runs.
        </Text>
        <Box mt="10px" textAlign="right">
          <Button variant="outline" size="sm" onClick={dismiss}>Got it</Button>
        </Box>
      </Popover.Content>
    </Popover>
  )
}
