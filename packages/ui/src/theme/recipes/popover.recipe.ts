import { defineSlotRecipe } from '@chakra-ui/react'

// Layered onto Chakra Popover (registered as `uiPopover` — the `popover` key would merge
// with Chakra's default popover recipe). Applied via css= like uiMenu onto Menu.
export const popoverSlotRecipe = defineSlotRecipe({
  className: 'ui-popover',
  slots: ['content'],
  base: {
    content: {
      bg: 'bg.surface',
      color: 'fg.default',
      border: '1px solid',
      borderColor: 'border.default',
      borderRadius: 'lg',
      boxShadow: 'md',
      p: '5px',
      minW: '200px',
      zIndex: 'dropdown',
      outline: 'none',
    },
  },
})
