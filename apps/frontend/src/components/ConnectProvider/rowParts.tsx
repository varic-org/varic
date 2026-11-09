// The provider card's small parts: its mark tile, a spinner, and how a primary that cannot act looks.
import { Box, Flex } from '@varic/ui'
import { ProviderMark } from '../../providers/marks'
import type { ProviderId } from '../../providers/types'

export function Spin() {
  return <Box w="12px" h="12px" borderRadius="full" borderWidth="2px" borderColor="info.solid/40" borderTopColor="info.solid" animation="spin 0.8s linear infinite" />
}

/** A dialog's primary that cannot act yet looks plainly off -- not the accent faded, which read
 *  the same as enabled on the lighter palette. */
export const CLEAR_DISABLED = { _disabled: { opacity: 1, bg: 'bg.hover', color: 'fg.subtle', borderColor: 'border.default', cursor: 'not-allowed' } } as const

/** The provider's mark in its tile, at the head of its card. */
export const MarkTile = ({ id, muted = false }: { id: ProviderId; muted?: boolean }) => <Flex align="center" justify="center" w="34px" h="34px"
  flexShrink={0} borderRadius="9px" bg="bg.hover" borderWidth="1px" borderColor="border.default"><ProviderMark id={id} muted={muted} /></Flex>
