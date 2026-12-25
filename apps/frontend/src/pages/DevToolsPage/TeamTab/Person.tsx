import { Box, Text } from '@varic/ui'

/** Identity column — shared by request rows and member rows so a person looks the
 *  same wherever they appear.
 *
 *  Collapses to ONE line when `name` and `email` are the same address. Since signup
 *  sets the username to the email, the two slots would otherwise print the identical
 *  string in two type sizes, which reads as a rendering bug. Compared
 *  case-insensitively because older accounts carry a derived username that may differ
 *  from the address only in case. */
export function Person({ name, email }: { name: string; email?: string }) {
  const primary = name || email || '—'
  const secondary = email && email.toLowerCase() !== primary.toLowerCase() ? email : null
  return (
    <Box minW="0">
      <Text textStyle="bodySmall" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">
        {primary}
      </Text>
      {secondary && (
        <Text
          textStyle="caption"
          color="fg.muted"
          overflow="hidden"
          textOverflow="ellipsis"
          whiteSpace="nowrap"
        >
          {secondary}
        </Text>
      )}
    </Box>
  )
}
