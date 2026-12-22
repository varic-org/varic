// The blank chat screen. The workspace's own chat starts on StartHere until an AI is connected.

import { Box, Flex, Text } from '@varic/ui'
import { MessageSquare } from '@varic/ui/icons'
import { colors } from '../../../design-system'
import { ReadyLine, StartHere } from './StartHere'
import type { AiState } from './aiState'

// The chat answers questions and builds nothing, so its blank screen says that and offers
// no control. Not "ask about this codebase": the code is only one of the things it answers
// from — it also reaches whatever the project has connected and whatever a person uploads.
const GENERAL_TITLE = 'Ask anything'
const GENERAL_LINE =
  "Answered from your code, whatever you've connected, and files you upload. Building happens in a workstream."
const GENERAL_EMPTY_LINE = 'This chat is empty.'

interface ChatEmptyStateProps {
  conversationId: string | null
  /** Whether the workspace's chat can answer; 'unknown' everywhere the start page does not belong. */
  ai: AiState
  onConnect: () => void
}

function ChatEmptyState({ conversationId, ai, onConnect }: ChatEmptyStateProps) {
  if (ai === 'loading' || ai === 'none') return <StartHere loading={ai === 'loading'} onConnect={onConnect} />
  return (
    <Flex
      minH="100%"
      align="center"
      justify="center"
      py="48px"
      px={{ base: '8px', md: '24px' }}
    >
      <Box w="100%" maxW="780px">
        <Flex align="center" gap="10px" mb="14px">
          <Flex
            w="34px"
            h="34px"
            borderRadius="10px"
            align="center"
            justify="center"
            bg="accent.subtle"
            color={colors.accent}
            border="1px solid"
            borderColor="accent.solid"
            flexShrink={0}
          >
            <MessageSquare size={18} />
          </Flex>
          <Box minW={0}>
            <Text fontFamily="body" fontSize="18px" fontWeight={750} color={colors.text} lineHeight="1.2">
              {GENERAL_TITLE}
            </Text>
            <Text fontFamily="body" fontSize="13px" color={colors.muted} lineHeight="1.45">
              {conversationId ? GENERAL_EMPTY_LINE : ai === 'ready' ? <ReadyLine /> : GENERAL_LINE}
            </Text>
          </Box>
        </Flex>

      </Box>
    </Flex>
  )
}

export { ChatEmptyState }
