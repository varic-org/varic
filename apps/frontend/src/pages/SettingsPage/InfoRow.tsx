import type { ReactNode } from 'react'
import { Code, Flex, Text } from '@varic/ui'

/** Label/value line inside a card. `divider` off on the last row — a trailing
 *  hairline against the card padding reads as a broken box. */
function InfoRow({ label, value, mono, divider = true }: {
  label: string
  value: ReactNode
  mono?: boolean
  divider?: boolean
}) {
  return (
    <Flex
      justify="space-between"
      align="center"
      gap="16px"
      py="10px"
      borderBottom={divider ? '1px solid' : undefined}
      borderColor="border.subtle"
      _first={{ pt: '0' }}
    >
      <Text textStyle="bodySmall" color="fg.muted" flexShrink={0}>{label}</Text>
      {mono ? (
        <Code textStyle="codeSmall" color="fg.default" minW="0">{value}</Code>
      ) : (
        <Text
          textStyle="bodySmall"
          minW="0"
          overflow="hidden"
          textOverflow="ellipsis"
          whiteSpace="nowrap"
        >
          {value}
        </Text>
      )}
    </Flex>
  )
}

export { InfoRow }
