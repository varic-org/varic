// The inspector's shared pieces: a titled section, a row-button's look, and a labelled switch row.
import type { ReactNode } from 'react'
import { Box, Flex, Switch, Text } from '@varic/ui'

export const LABEL = { fontSize: '11px', fontWeight: 600, letterSpacing: '0.07em', textTransform: 'uppercase', color: 'fg.subtle' } as const
export const ROW = { variant: 'ghost', w: '100%', h: 'auto', px: '8px', py: '7px', gap: '10px', justifyContent: 'flex-start', textAlign: 'left',
  fontWeight: 'normal', whiteSpace: 'normal', borderRadius: '8px' } as const
export const SMALL = { fontSize: '12px', color: 'fg.muted', lineHeight: '1.45' } as const

export function Section({ title, aside, children }: { title: string; aside?: ReactNode; children: ReactNode }) {
  return <Flex as="section" aria-label={title} direction="column" gap="6px" py="16px" borderTopWidth="2px" borderColor="fg.muted/40">
    <Flex align="center" gap="8px"><Text as="h2" {...LABEL}>{title}</Text>
      {aside && <Text ml="auto" fontSize="12px" color="fg.muted" truncate>{aside}</Text>}</Flex>
    {children}
  </Flex>
}

/** One switch, named by its row's label (R675); `note` sits under the label. */
export function Toggle({ label, checked, disabled, note, onChange }: { label: string; checked: boolean; disabled?: boolean; note?: ReactNode; onChange: (on: boolean) => void }) {
  return <Flex align="center" gap="10px" minH="34px" px="8px">
    <Box flex="1" minW="0"><Text fontSize="13.5px">{label}</Text>{note && <Box {...SMALL}>{note}</Box>}</Box>
    <Box flexShrink={0}><Switch aria-label={label} checked={checked} disabled={disabled} onChange={onChange} /></Box>
  </Flex>
}

/** A warning with what is wrong and its fix (R614). */
export function Needs({ title, children }: { title: string; children: ReactNode }) {
  return <Box role="note" mx="8px" p="10px 12px" borderRadius="10px" bg="warning.subtle" borderWidth="1px" borderColor="warning.solid/30" fontSize="12.5px" lineHeight="1.45">
    <Text as="span" fontWeight={600} color="warning.solid">{title}</Text>{' '}{children}
  </Box>
}
