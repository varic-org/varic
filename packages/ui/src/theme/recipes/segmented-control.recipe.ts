import { defineSlotRecipe } from '@chakra-ui/react'

// Hand-rolled tablist or radiogroup (no Chakra machinery). Selected state keys off
// aria-selected (tabs) or aria-checked (radio),
// declared after _hover so the accent color wins while hovering the active segment.
export const segmentedControlSlotRecipe = defineSlotRecipe({
  className: 'ui-segmented-control',
  slots: ['root', 'item', 'icon'],
  base: {
    root: {
      display: 'inline-flex',
      gap: '2px',
      p: '2px',
      bg: 'bg.hover',
      borderRadius: '8px',
    },
    item: {
      display: 'inline-flex',
      alignItems: 'center',
      justifyContent: 'center',
      gap: '6px',
      fontFamily: 'body',
      fontWeight: '500',
      color: 'fg.muted',
      bg: 'transparent',
      border: 'none',
      borderRadius: '6px',
      px: '10px',
      cursor: 'pointer',
      userSelect: 'none',
      whiteSpace: 'nowrap',
      transition: 'background 0.12s, color 0.12s',
      _hover: {
        color: 'fg.default',
      },
      _focusVisible: {
        outline: '2px solid',
        outlineColor: 'focusRing',
        outlineOffset: '-2px',
      },
      '&[aria-selected=true], &[aria-checked=true]': {
        bg: 'bg.canvas',
        color: 'fg.default',
        fontWeight: '600',
        boxShadow: '0 1px 2px rgba(0, 0, 0, 0.12)',
      },
      _disabled: {
        cursor: 'not-allowed',
        opacity: 0.5,
      },
    },
    icon: {
      display: 'inline-flex',
      alignItems: 'center',
      flexShrink: 0,
    },
  },
  variants: {
    size: {
      sm: {
        item: { fontSize: '12.5px', h: '26px' },
      },
      md: {
        item: { fontSize: '13px', h: '30px' },
      },
    },
  },
  defaultVariants: {
    size: 'md',
  },
})
