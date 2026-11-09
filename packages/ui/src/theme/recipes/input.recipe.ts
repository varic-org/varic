import { defineRecipe } from '@chakra-ui/react'

// Calibrated to today's input: 6px/10px pad, 14px text, 1px border, radius md, fill = page bg.
export const inputRecipe = defineRecipe({
  className: 'ui-input',
  base: {
    fontFamily: 'body',
    fontSize: '14px',
    color: 'fg.default',
    borderRadius: 'md',
    width: '100%',
    outline: 'none',
    transition: 'border-color 0.12s, box-shadow 0.12s',
    _placeholder: { color: 'fg.subtle' },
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
      outline: {
        bg: 'bg.input',
        border: '1px solid',
        borderColor: 'border.default',
      },
      filled: {
        bg: 'bg.subtle',
        border: '1px solid transparent',
        _hover: { bg: 'bg.hover' },
      },
    },
    size: {
      sm: { height: '28px', px: '2.5', fontSize: '13px' },
      md: { height: '32px', px: '2.5', py: '1.5' },
      lg: { height: '38px', px: '3', fontSize: '15px' },
    },
  },
  defaultVariants: {
    variant: 'outline',
    size: 'md',
  },
})
