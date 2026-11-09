import { defineSlotRecipe } from '@chakra-ui/react'

// A radiogroup of cards: one choice, each explaining itself in a title and a line under it.
// The checked card keys off aria-checked, declared after _hover so the accent wins while hovering.
export const choiceCardsSlotRecipe = defineSlotRecipe({
  className: 'ui-choice-cards',
  slots: ['root', 'card', 'title', 'description'],
  base: {
    root: {
      display: 'grid',
      gap: '10px',
    },
    card: {
      display: 'flex',
      flexDirection: 'column',
      alignItems: 'flex-start',
      gap: '2px',
      p: '12px 14px',
      textAlign: 'left',
      fontFamily: 'body',
      color: 'fg.default',
      bg: 'bg.canvas',
      borderWidth: '1px',
      borderStyle: 'solid',
      borderColor: 'border.default',
      borderRadius: '10px',
      cursor: 'pointer',
      transition: 'background 0.12s, border-color 0.12s',
      _hover: { bg: 'bg.hover' },
      _focusVisible: { outline: '2px solid', outlineColor: 'focusRing', outlineOffset: '2px' },
      '&[aria-checked=true]': { bg: 'accent.subtle', borderColor: 'accent.solid' },
      _disabled: { cursor: 'not-allowed', opacity: 0.5 },
    },
    title: {
      display: 'flex',
      alignItems: 'center',
      gap: '8px',
      fontSize: '14px',
      fontWeight: '600',
      whiteSpace: 'normal',
    },
    description: {
      display: 'block',
      fontSize: '12.5px',
      fontWeight: 'normal',
      color: 'fg.muted',
      whiteSpace: 'normal',
    },
  },
})
