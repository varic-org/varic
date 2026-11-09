import { Box, Skeleton } from '@varic/ui'

// What a workspace page shows while what it needs is still being read: a skeleton of a page,
// never an empty content area.
export function PageSkeleton() {
  return (
    <Box h="100%" p="28px" role="status" aria-label="Loading" aria-busy="true">
      <Skeleton h="22px" w="180px" borderRadius="6px" mb="20px" />
      {[0, 1, 2].map(i => <Skeleton key={i} h="58px" borderRadius="8px" mb="12px" />)}
    </Box>
  )
}
