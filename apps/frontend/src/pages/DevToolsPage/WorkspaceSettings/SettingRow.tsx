// A workspace setting's row (Settings › This computer): what it is, where it lives, whose, and
// whether it is connected.
import type { ReactNode } from 'react'
import { Badge, Box, Flex, Text } from '@varic/ui'

export function Row({ label, hint, connected, whose, children }: { label: string; hint: ReactNode; connected: boolean; whose?: string; children?: ReactNode }) {
  return (
    <Flex align="center" gap="12px">
      <Box flex="1" minW="0">
        <Text fontWeight={600} fontSize="15px">{label}</Text>
        <Text fontSize="12.5px" color="fg.muted">{hint}</Text>
      </Box>
      {whose && <Badge tone="neutral" variant="outline" size="sm" shape="pill">{whose}</Badge>}
      <Badge tone={connected ? 'success' : 'neutral'} variant="subtle" size="sm" shape="pill">
        {connected ? 'Connected' : 'Not connected'}
      </Badge>
      {children}
    </Flex>
  )
}

export const CARD = { borderWidth: '1px', borderColor: 'border.default', borderRadius: '14px', px: '16px', py: '12px' } as const
