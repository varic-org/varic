import { useState } from 'react'
import { Box, Flex, Text, Code, Button } from '@varic/ui'
import { colors, Logo } from '../design-system'
import { authClient } from './authClient'

export default function NotAuthorizedPage({ onLogout }: { onLogout: () => void }) {
  const [loading, setLoading] = useState(false)

  const handleLogout = async () => {
    setLoading(true)
    try {
      await authClient.logout()
    } finally {
      onLogout()
    }
  }

  return (
    <Flex h="100vh" align="center" justify="center" bg={colors.bg}>
      <Box
        bg={colors.cardBg}
        border="1px solid"
        borderColor={colors.border}
        borderRadius="8px"
        p="32px"
        w="380px"
      >
        <Flex align="center" gap="10px" mb="20px">
          <Logo height={22} fallbackMode="dark" />
          <Code textStyle="codeSmall" color={colors.muted}>control</Code>
        </Flex>
        <Text textStyle="body" fontSize="14px" color={colors.text} mb="8px">
          This account isn't authorized for the operator console.
        </Text>
        <Text textStyle="body" fontSize="13px" color={colors.muted} mb="24px">
          Ask an administrator to grant staff access, then sign in again.
        </Text>
        <Button
          type="button"
          onClick={handleLogout}
          loading={loading}
          loadingText="Signing out…"
          bg="transparent"
          color={colors.accent}
          border="1px solid"
          borderColor={colors.border}
          borderRadius="4px"
          py="10px"
          h="auto"
          minH="0"
          w="100%"
          fontSize="14px"
          fontWeight={600}
        >
          Sign out
        </Button>
      </Box>
    </Flex>
  )
}
