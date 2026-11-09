import { useState } from 'react'
import { Box, Flex, Text, Code, Field, Input, Button } from '@varic/ui'
import { colors, Logo } from '../design-system'
import { authClient, type MeOut } from './authClient'

// Match today's plain control-panel label/input/button (Field/Input/Button defaults
// are calibrated for the frontend, so override to the control-panel's lighter look).
const fieldCss = {
  gap: '4px',
  '& label': {
    color: colors.muted,
    fontSize: '13px',
    fontWeight: 400,
    letterSpacing: 0,
    textTransform: 'none',
  },
} as const

const inputProps = {
  bg: colors.bg,
  color: colors.text,
  borderColor: colors.border,
  borderRadius: '4px',
  px: '12px',
  py: '8px',
  h: 'auto',
  w: '100%',
  fontSize: '14px',
} as const

export default function LoginPage({ onLogin }: { onLogin: (me: MeOut) => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    setLoading(true)
    try {
      const me = await authClient.login(email.trim().toLowerCase(), password)
      onLogin(me)
    } catch {
      setError("That email and password don't match an account.")
    } finally {
      setLoading(false)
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
        w="360px"
      >
        <Flex align="center" gap="10px" mb="24px">
          <Logo height={22} fallbackMode="dark" />
          <Code textStyle="codeSmall" color={colors.muted}>control</Code>
        </Flex>
        <Box as="form" onSubmit={handleSubmit}>
          <Field label="Email" mb="16px" css={fieldCss}>
            <Input
              type="email"
              inputMode="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              autoComplete="email"
              {...inputProps}
            />
          </Field>
          <Field label="Password" mb="20px" css={fieldCss}>
            <Input
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              {...inputProps}
            />
          </Field>
          {error && (
            <Text color={colors.riskOff} fontSize="13px" mt="0" mb="12px">
              {error}
            </Text>
          )}
          <Button
            type="submit"
            loading={loading}
            loadingText="Signing in…"
            bg={colors.accent}
            color={colors.headerBg}
            border="none"
            borderRadius="4px"
            py="10px"
            h="auto"
            minH="0"
            w="100%"
            fontSize="14px"
            fontWeight={600}
          >
            Sign in
          </Button>
        </Box>
      </Box>
    </Flex>
  )
}
