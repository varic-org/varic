import { Box, Button, Flex, Text } from '@varic/ui'
import { TriangleAlert } from '@varic/ui/icons'
import { otherSourcesLine } from '../Onboarding/onboardingState'

// Chat keeps working while the project's box is away — answers just cannot read the code.
// This strip says exactly that, names what still answers, and offers the one fix.
export function BoxOfflineNotice({ sourceNames, onChangeBox }: {
  sourceNames: string[]
  onChangeBox: () => void
}) {
  const others = otherSourcesLine(sourceNames)
  return (
    <Flex role="status" align="center" gap="8px" px="16px" py="7px" bg="warning.subtle"
      borderBottom="1px solid" borderColor="border.default" flexShrink={0}>
      <Box as="span" display="flex" color="warning.solid"><TriangleAlert size={13} /></Box>
      <Text as="span" fontSize="12px" lineHeight="1.5">
        <Text as="span" fontSize="inherit" lineHeight="inherit" fontWeight={600}>Worker offline: answers can’t see the code.</Text>
        {others && <Text as="span" fontSize="inherit" lineHeight="inherit" color="fg.muted">{' '}{others}</Text>}
      </Text>
      <Box flex="1" />
      <Button variant="plain" onClick={onChangeBox} color="accent.solid" fontSize="12px" fontWeight={400}
        whiteSpace="nowrap" _hover={{ textDecoration: 'underline' }}>
        Change worker
      </Button>
    </Flex>
  )
}
