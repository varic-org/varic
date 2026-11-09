import { forwardRef } from 'react'
import { chakra } from '@chakra-ui/react'
import type { RecipeVariantProps, HTMLChakraProps } from '@chakra-ui/react'
import { textareaRecipe } from '../theme/recipes/textarea.recipe'
import { useFieldControl } from './Field'

const ChakraTextarea = chakra('textarea', textareaRecipe)

type TextareaVariants = RecipeVariantProps<typeof textareaRecipe>

export interface TextareaProps
  extends Omit<HTMLChakraProps<'textarea'>, 'size'>,
    TextareaVariants {
  invalid?: boolean
  autoresize?: boolean
}

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaProps>(
  function Textarea({ invalid, autoresize, resize, ...rest }, ref) {
    const field = useFieldControl()
    return (
      <ChakraTextarea
        ref={ref}
        aria-invalid={invalid || undefined}
        resize={resize ?? 'vertical'}
        fieldSizing={autoresize ? 'content' : undefined}
        {...field}
        {...rest}
      />
    )
  },
)
