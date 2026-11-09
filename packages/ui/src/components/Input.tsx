import { forwardRef } from 'react'
import { chakra } from '@chakra-ui/react'
import type { RecipeVariantProps, HTMLChakraProps } from '@chakra-ui/react'
import { inputRecipe } from '../theme/recipes/input.recipe'
import { useFieldControl } from './Field'

const ChakraInput = chakra('input', inputRecipe)

type InputVariants = RecipeVariantProps<typeof inputRecipe>

export interface InputProps
  extends Omit<HTMLChakraProps<'input'>, 'size'>,
    InputVariants {
  invalid?: boolean
}

export const Input = forwardRef<HTMLInputElement, InputProps>(
  function Input({ invalid, ...rest }, ref) {
    const field = useFieldControl()
    return (
      <ChakraInput ref={ref} aria-invalid={invalid || undefined} {...field} {...rest} />
    )
  },
)
