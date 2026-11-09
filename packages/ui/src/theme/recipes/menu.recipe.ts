import { defineSlotRecipe } from '@chakra-ui/react'

// Layered onto Chakra Menu (registered as `uiMenu` — the `menu` key would merge
// with Chakra's default menu recipe). Applied via css= like modal onto Dialog.
export const menuSlotRecipe = defineSlotRecipe({
  className: 'ui-menu',
  slots: ['content', 'item', 'label', 'separator', 'itemIndicator'],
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
    item: {
      display: 'flex',
      alignItems: 'center',
      gap: '8px',
      fontSize: '13px',
      color: 'fg.default',
      borderRadius: '5px',
      px: '10px',
      py: '7px',
      cursor: 'pointer',
      userSelect: 'none',
      transition: 'background 0.12s',
      _hover: {
        bg: 'bg.hover',
      },
      _highlighted: {
        bg: 'bg.hover',
      },
      _disabled: {
        opacity: '0.5',
        cursor: 'not-allowed',
      },
      '&[data-tone=danger]': {
        color: 'danger.solid',
        _hover: {
          bg: 'danger.subtle',
        },
        _highlighted: {
          bg: 'danger.subtle',
        },
      },
    },
    label: {
      fontSize: '11px',
      fontWeight: '600',
      textTransform: 'uppercase',
      letterSpacing: '0.05em',
      color: 'fg.muted',
      px: '10px',
      pt: '7px',
      pb: '3px',
    },
    separator: {
      borderColor: 'border.subtle',
      my: '5px',
    },
    itemIndicator: {
      display: 'inline-flex',
      alignItems: 'center',
      justifyContent: 'center',
      width: '14px',
      flexShrink: 0,
      fontSize: '11px',
      color: 'accent.solid',
      '&[data-state=unchecked]': {
        visibility: 'hidden',
      },
    },
  },
})
