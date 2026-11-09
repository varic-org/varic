import { defineRecipe } from '@chakra-ui/react'

export const textareaRecipe = defineRecipe({
  className: 'ui-textarea',
  base: {
    fontFamily: 'body',
    fontSize: '14px',
    color: 'fg.default',
    borderRadius: 'md',
    width: '100%',
    outline: 'none',
    lineHeight: '1.5',
    px: '2.5',
    py: '1.5',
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
      sm: { fontSize: '13px' },
      md: {},
      lg: { fontSize: '15px' },
    },
  },
  defaultVariants: {
    variant: 'outline',
    size: 'md',
  },
})
