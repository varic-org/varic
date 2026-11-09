import { forwardRef } from 'react'
import { chakra } from '@chakra-ui/react'
import type { RecipeVariantProps, HTMLChakraProps } from '@chakra-ui/react'
import { selectRecipe } from '../theme/recipes/select.recipe'
import { useFieldControl } from './Field'

const ChakraSelect = chakra('select', selectRecipe)

type SelectVariants = RecipeVariantProps<typeof selectRecipe>

// Native <select>. Pass <option> children directly.
export interface SelectProps
  extends Omit<HTMLChakraProps<'select'>, 'size'>,
    SelectVariants {
  invalid?: boolean
}

export const Select = forwardRef<HTMLSelectElement, SelectProps>(
  function Select({ invalid, children, ...rest }, ref) {
    const field = useFieldControl()
    return (
      <ChakraSelect ref={ref} aria-invalid={invalid || undefined} {...field} {...rest}>
        {children}
      </ChakraSelect>
    )
  },
)
