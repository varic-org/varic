import { Box, Flex, Skeleton } from '@varic/ui'

// Varied title widths so three cards read as a list, not a stamped row.
const TITLE_WIDTHS = ['55%', '42%', '64%']

/** ProjectCard's outer box with its lines as bars, sized between the 2- and 3-line real
 *  cards (92–117px measured) so the grid barely moves when data lands.
 *  The left bar stays neutral: the accent means "real". */
export function SkeletonCard({ index }: { index: number }) {
  return (
    <Box aria-hidden px="20px" py="16px" bg="bg.surface" border="1px solid" borderColor="border.default"
      borderRadius="10px" borderLeft="4px solid" borderLeftColor="border.default" display="flex" flexDirection="column">
      <Flex h="22px" align="center" gap="8px" mb="4px">
        <Skeleton h="14px" w={TITLE_WIDTHS[index % 3]} />
        <Skeleton h="18px" w="48px" borderRadius="full" />
      </Flex>
      <Flex h="17px" align="center" mb="8px"><Skeleton h="11px" w="70%" /></Flex>
      <Flex h="13px" align="center" mt="auto" pt="8px"><Skeleton h="9px" w="64px" /></Flex>
    </Box>
  )
}
