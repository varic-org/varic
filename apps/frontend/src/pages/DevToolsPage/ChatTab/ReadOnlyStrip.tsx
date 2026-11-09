import { Box, Button, Flex, Text } from '@varic/ui'
import { Copy, Lock } from '@varic/ui/icons'
import { colors } from '../../../design-system'

// Composer stand-in for a chat this person cannot post to — same outer shell as the
// Composer so the layout doesn't shift. A shipped workstream has no button (the shipped
// banner above owns "Go to General"); a teammate's shared chat offers a copy of one's own.
export function ReadOnlyStrip({ sharedBy = null, onCopy }: { sharedBy?: string | null; onCopy?: () => void }) {
  return (
    <Box borderTop={`1px solid ${colors.border}`} bg={colors.cardBg} px="20px" py="14px" flexShrink={0}>
      <Flex align="center" gap="10px" minH="28px">
        <Lock size={15} color={colors.muted} />
        <Text fontFamily="body" fontSize="13px" color={colors.muted} lineHeight="1.45" flex="1">
          {sharedBy
            ? `Shared by ${sharedBy} — you can read it, and copy it to carry on in a chat of your own.`
            : 'This workstream shipped — messages here are read-only.'}
        </Text>
        {sharedBy && onCopy && (
          <Button variant="ghost" size="sm" onClick={onCopy}>
            <Copy size={13} /> Copy to my chats
          </Button>
        )}
      </Flex>
    </Box>
  )
}
