import type { ReactNode } from 'react'
import { Box, Flex, Text } from '@varic/ui'

export const LBL = { fontSize: '11px', fontWeight: 600, letterSpacing: '0.07em', textTransform: 'uppercase', color: 'fg.muted' } as const

export function Panel({ title, aside, children }: { title: string; aside?: ReactNode; children: ReactNode }) {
  return <Box as="section" aria-label={title} minW="0">
    <Flex align="center" gap="12px" mb="8px"><Text as="h3" {...LBL} flex="1">{title}</Text>{aside}</Flex>
    {children}
  </Box>
}

export function Tile({ label, value, note, tone }: { label: string; value: string; note?: string; tone?: string }) {
  return <Flex direction="column" minW="0">
    <Text fontSize="26px" fontWeight={600} lineHeight="1.2" letterSpacing="-0.01em" fontVariantNumeric="tabular-nums">{value}</Text>
    <Text fontSize="12px" color="fg.muted" mt="2px">{label}</Text>
    {note && <Text fontSize="12px" color={tone ?? 'fg.subtle'}>{note}</Text>}
  </Flex>
}
