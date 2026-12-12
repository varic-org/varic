import { Box, Flex, Text } from '@varic/ui'

// The backend runs Django's AUTH_PASSWORD_VALIDATORS and returns their messages joined
// into one `detail`, and that text is the authority.
// Client-side mirrors of three of the four server validators, shown live so the user
// isn't guessing. Deliberately advisory — they gate nothing. CommonPasswordValidator
// needs a 20k-word list and cannot be mirrored at all, so the server stays the only
// verdict and these must never be treated as one.
function similarToEmail(password: string, email: string): boolean {
  const local = email.split('@')[0].trim().toLowerCase()
  const pw = password.toLowerCase()
  // Below 3 chars a substring hit is coincidence, not similarity — "e" is in half the
  // addresses on earth, and flagging it would make the rule read as broken.
  if (local.length < 3 || pw.length < 3) return false
  return pw.includes(local) || local.includes(pw)
}

interface PasswordRulesProps {
  password: string
  email: string
}

export function PasswordRules({ password, email }: PasswordRulesProps) {
  const rules = [
    { label: 'At least 10 characters', ok: password.length >= 10 },
    { label: 'Not only numbers', ok: password.length > 0 && !/^\d+$/.test(password) },
    { label: 'Not too similar to your email', ok: password.length > 0 && !similarToEmail(password, email) },
  ]
  return (
    <Box mb="20px">
      {rules.map(rule => (
        <Flex key={rule.label} align="center" gap="6px" mb="3px">
          <Text
            as="span"
            fontSize="12px"
            lineHeight="1.5"
            w="10px"
            color={rule.ok ? 'success.solid' : 'fg.muted'}
            aria-hidden="true"
          >
            {rule.ok ? '✓' : '·'}
          </Text>
          <Text as="span" fontSize="12px" lineHeight="1.5" color={rule.ok ? 'fg.default' : 'fg.muted'}>
            {rule.label}
          </Text>
        </Flex>
      ))}
    </Box>
  )
}
