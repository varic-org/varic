import type { ReactNode } from 'react'
import { Box, Flex, Text } from '@varic/ui'

export function Panel({ title, children }: { title: string; children: ReactNode }) {
  return <Box bg="bg.surface" borderWidth="1px" borderColor="border.default" borderRadius="10px" px="16px" py="14px">
    <Text fontSize="13px" fontWeight={650} mb="10px">{title}</Text>
    {children}
  </Box>
}

export function Tile({ label, value, note, tone }: { label: string; value: string; note?: string; tone?: string }) {
  return <Flex direction="column" gap="4px" bg="bg.surface" borderWidth="1px" borderColor="border.default" borderRadius="10px" px="16px" py="14px" minW="0">
    <Text fontSize="12px" color="fg.muted">{label}</Text>
    <Text fontSize="26px" fontWeight={600} lineHeight="1.1" letterSpacing="-0.01em" fontVariantNumeric="tabular-nums">{value}</Text>
    <Text fontSize="12px" color={tone ?? 'fg.muted'} minH="16px">{note}</Text>
  </Flex>
}
