import { forwardRef } from 'react'
import { chakra } from '@chakra-ui/react'
import type { HTMLChakraProps } from '@chakra-ui/react'

// Uppercase eyebrow label (the 11px/600/0.08em pattern). For form labels use <Field label>.
export interface LabelProps extends HTMLChakraProps<'label'> {}

export const Label = forwardRef<HTMLLabelElement, LabelProps>(
  function Label({ textStyle, color, ...rest }, ref) {
    return (
      <chakra.label
        ref={ref}
        textStyle={textStyle ?? 'label'}
        color={color ?? 'fg.muted'}
        {...rest}
      />
    )
  },
)
