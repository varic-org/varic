import { defineSlotRecipe } from '@chakra-ui/react'

export const fieldSlotRecipe = defineSlotRecipe({
  className: 'ui-field',
  slots: ['root', 'label', 'helperText', 'errorText', 'requiredIndicator'],
  base: {
    root: {
      display: 'flex',
      flexDirection: 'column',
      gap: '1.5',
      width: '100%',
    },
    label: {
      textStyle: 'label',
      color: 'fg.muted',
      display: 'flex',
      alignItems: 'center',
      gap: '1',
    },
    requiredIndicator: {
      color: 'danger.solid',
    },
    helperText: {
      fontFamily: 'body',
      fontSize: '12px',
      color: 'fg.muted',
    },
    errorText: {
      fontFamily: 'body',
      fontSize: '12px',
      color: 'danger.solid',
    },
  },
})
