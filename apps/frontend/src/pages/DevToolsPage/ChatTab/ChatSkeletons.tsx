import { Box, Flex, Skeleton } from '@varic/ui'

// What AI Chat shows while what it needs is still being read: skeletons shaped like what
// replaces them, never an empty list or a blank transcript that content then pops into.

/** The chat list's rows while the list is being fetched. */
export function ConversationListSkeleton() {
  return (
    <Box role="status" aria-label="Loading chats" aria-busy="true" px="8px" py="8px">
      {[0, 1, 2, 3, 4].map(i => (
        <Box key={i} py="8px">
          <Skeleton h="12px" w={i % 2 ? '70%' : '85%'} mb="6px" />
          <Skeleton h="10px" w="40%" />
        </Box>
      ))}
    </Box>
  )
}

/** A conversation's turns while its messages are being fetched. */
export function TranscriptSkeleton() {
  return (
    <Box role="status" aria-label="Loading conversation" aria-busy="true" maxW="760px" mx="auto">
      <Flex justify="flex-end" mb="24px">
        <Skeleton h="40px" w="45%" borderRadius="12px" />
      </Flex>
      <Box mb="28px">
        <Skeleton h="13px" w="92%" mb="10px" />
        <Skeleton h="13px" w="84%" mb="10px" />
        <Skeleton h="13px" w="60%" />
      </Box>
      <Flex justify="flex-end" mb="24px">
        <Skeleton h="32px" w="32%" borderRadius="12px" />
      </Flex>
      <Box>
        <Skeleton h="13px" w="88%" mb="10px" />
        <Skeleton h="13px" w="70%" />
      </Box>
    </Box>
  )
}
