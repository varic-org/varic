import { defineRecipe } from '@chakra-ui/react'

// Native <select> styled to match Input. Chevron via background image; color-scheme per mode.
export const selectRecipe = defineRecipe({
  className: 'ui-select',
  base: {
    fontFamily: 'body',
    fontSize: '14px',
    color: 'fg.default',
    borderRadius: 'md',
    width: '100%',
    outline: 'none',
    cursor: 'pointer',
    appearance: 'none',
    bg: 'bg.input',
    border: '1px solid',
    borderColor: 'border.default',
    backgroundRepeat: 'no-repeat',
    backgroundPosition: 'right 10px center',
    backgroundSize: '14px',
    backgroundImage:
      'url("data:image/svg+xml;utf8,<svg xmlns=\'http://www.w3.org/2000/svg\' width=\'14\' height=\'14\' viewBox=\'0 0 24 24\' fill=\'none\' stroke=\'%23888\' stroke-width=\'2\'><polyline points=\'6 9 12 15 18 9\'/></svg>")',
    _light: { colorScheme: 'light' },
    _dark: { colorScheme: 'dark' },
    transition: 'border-color 0.12s, box-shadow 0.12s',
    _disabled: { opacity: 0.5, cursor: 'not-allowed' },
    _focusVisible: {
      borderColor: 'border.emphasis',
      boxShadow: 'focus',
    },
    '&[aria-invalid="true"]': {
      borderColor: 'danger.solid',
    },
  },
  variants: {
    variant: {
      outline: {},
      filled: {
        bg: 'bg.subtle',
        border: '1px solid transparent',
      },
    },
    size: {
      sm: { height: '28px', pl: '2.5', pr: '7', fontSize: '13px' },
      md: { height: '32px', pl: '2.5', pr: '8' },
      lg: { height: '38px', pl: '3', pr: '8', fontSize: '15px' },
    },
  },
  defaultVariants: {
    variant: 'outline',
    size: 'md',
  },
})
