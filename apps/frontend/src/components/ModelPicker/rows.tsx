// The two presentational leaves of the popover: the provider swatch and one row of
// the left-hand listbox.
import type { ReactNode } from 'react'
import { Box } from '@varic/ui'

function ProviderDot({ color, size, radius }: { color: string; size: string; radius: string }) {
  return <Box w={size} h={size} borderRadius={radius} bg={color} flexShrink="0" />
}

// A left-list row. NOT a raw <button> (ESLint ban) — a div with role="option",
// virtually focused via aria-activedescendant from the search combobox (the
// same hand-rolled-listbox idiom as OptionSelect).
function ModelRow({
  id, selected, highlighted, disabled, title, onHover, onPick, children,
}: {
  id: string
  selected: boolean
  highlighted: boolean
  disabled?: boolean
  title?: string
  onHover: () => void
  onPick: () => void
  children: ReactNode
}) {
  return (
    <Box
      id={id}
      role="option"
      aria-selected={selected}
      aria-disabled={disabled || undefined}
      title={title}
      borderRadius="5px"
      px="10px"
      py="7px"
      cursor={disabled ? 'not-allowed' : 'pointer'}
      userSelect="none"
      opacity={disabled ? 0.55 : 1}
      bg={selected ? 'accent.subtle' : highlighted ? 'bg.hover' : undefined}
      _hover={{ bg: selected ? 'accent.subtle' : 'bg.hover' }}
      // The pointer MOVING over a row, not a row drawn under a pointer at rest: a picker that
      // reopens where a dialog's button was would land on whatever row is there.
      onMouseMove={onHover}
      onClick={onPick}
    >
      {children}
    </Box>
  )
}

export { ModelRow, ProviderDot }
