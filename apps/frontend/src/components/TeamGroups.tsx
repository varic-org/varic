import type { ReactNode } from 'react'
import { Flex, Text } from '@varic/ui'

const LINE = { px: '10px', fontSize: '12.5px', color: 'fg.muted' } as const

/** One group of a list: its title, a hint, and its rows -- or why there are none. */
export function Group({ title, icon, hint, empty, children }: {
  title?: string; icon?: ReactNode; hint?: string; empty?: string; children?: ReactNode
}) {
  return (
    <Flex direction="column" gap="4px">
      {title && <Flex as="h3" align="center" gap="6px" p="6px 10px 0" fontSize="11px" fontWeight={600} letterSpacing="0.07em" textTransform="uppercase"
        color="fg.subtle">{icon}{title}</Flex>}
      {hint && <Text {...LINE} mb="4px">{hint}</Text>}
      {children || (empty && <Text {...LINE}>{empty}</Text>)}
    </Flex>
  )
}
