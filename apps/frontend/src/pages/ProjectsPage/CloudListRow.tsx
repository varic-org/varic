import { Button, Flex, Text } from '@varic/ui'
import type { CloudList } from '../../utils/cloudProjects'

/** The one quiet row under the list when cloud projects are not there to draw: the server
 *  could not be reached. Nothing in every other state. */
export function CloudListRow({ cloud, onRetry }: {
  cloud: CloudList<{ id: number }>
  onRetry: () => void
}) {
  if (cloud.kind !== 'unreachable') return null
  return (
    <Flex role="status" align="center" justify="space-between" gap="12px" mt="20px" px="20px" py="12px"
      border="1px dashed" borderColor="border.default" borderRadius="10px">
      <Text textStyle="bodySmall" color="fg.muted">{cloud.text}</Text>
      <Button variant="outline" size="sm" onClick={onRetry}>Retry</Button>
    </Flex>
  )
}
