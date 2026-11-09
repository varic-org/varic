import { Box, Flex, Text, Badge } from '@varic/ui'

// Shown for a project on this computer where a feature is cloud-only. Better than a dead
// button that 404s: name the feature and point the user at the cloud.
export default function CloudOnlyNotice({ feature, detail }: { feature: string; detail?: string }) {
  return (
    <Box h="100%" display="flex" alignItems="center" justifyContent="center" p="40px">
      <Flex
        direction="column"
        align="center"
        gap="10px"
        maxW="520px"
        m="auto"
        textAlign="center"
        bg="bg.subtle"
        border="1px solid"
        borderColor="border.default"
        borderRadius="10px"
        p="28px 32px"
      >
        <Badge tone="info" variant="subtle" shape="pill" size="sm">Cloud</Badge>
        <Text textStyle="body" fontWeight={700} color="fg.default">
          {feature} is available in the cloud
        </Text>
        <Text textStyle="bodySmall" color="fg.muted" lineHeight="1.6">
          {detail ?? "This feature isn't available in local mode yet. Switch to a cloud project to use it."}
        </Text>
      </Flex>
    </Box>
  )
}
