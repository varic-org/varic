import { Box, Flex } from '@varic/ui'

/** Loading placeholder shaped like the pane it replaces, so the layout doesn't jump
 *  when the roster lands. Static on purpose — a pulse animation would need a keyframe
 *  that isn't in the design system. */
function PaneSkeleton() {
  return (
    <Box role="status" aria-label="Loading settings" aria-busy="true">
      <Box h="22px" w="160px" bg="bg.subtle" borderRadius="6px" mb="10px" />
      <Box h="14px" w="300px" bg="bg.subtle" borderRadius="6px" mb="24px" />
      <Box border="1px solid" borderColor="border.subtle" borderRadius="10px" p="16px">
        {[0, 1, 2].map(i => (
          <Flex key={i} justify="space-between" align="center" gap="12px" py="12px">
            <Box>
              <Box h="13px" w="150px" bg="bg.subtle" borderRadius="4px" mb="6px" />
              <Box h="11px" w="210px" bg="bg.subtle" borderRadius="4px" />
            </Box>
            <Box h="26px" w="130px" bg="bg.subtle" borderRadius="6px" />
          </Flex>
        ))}
      </Box>
    </Box>
  )
}

export { PaneSkeleton }
