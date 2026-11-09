import { Box } from '@varic/ui'
import { colors } from '../design-system'

/** The glance tables' shared cell: one density for runners, boxes and the work queue. */
export const cell = {
  px: '14px',
  py: '0',
  borderBottom: '1px solid',
  borderColor: colors.rowBorder,
  h: '44px',
} as const

export function HeaderCell({ label, w }: { label: string; w?: string }) {
  return (
    <Box
      as="th"
      textAlign="left"
      textStyle="h2"
      fontSize="11px"
      fontWeight={600}
      letterSpacing="0.4px"
      textTransform="uppercase"
      color={colors.muted}
      px="14px"
      py="8px"
      w={w}
    >
      {label}
    </Box>
  )
}
