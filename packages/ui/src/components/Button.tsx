import { forwardRef } from 'react'
import type { ButtonHTMLAttributes, ReactNode } from 'react'
import { chakra, Spinner } from '@chakra-ui/react'
import type { RecipeVariantProps, HTMLChakraProps } from '@chakra-ui/react'
import { buttonRecipe } from '../theme/recipes/button.recipe'

const ChakraButton = chakra('button', buttonRecipe)

type ButtonVariants = RecipeVariantProps<typeof buttonRecipe>

export interface ButtonProps
  extends HTMLChakraProps<'button'>,
    ButtonVariants {
  loading?: boolean
  loadingText?: ReactNode
  leftIcon?: ReactNode
  rightIcon?: ReactNode
  disabled?: ButtonHTMLAttributes<HTMLButtonElement>['disabled']
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(
  function Button(
    { loading, loadingText, leftIcon, rightIcon, disabled, children, ...rest },
    ref,
  ) {
    return (
      <ChakraButton
        ref={ref}
        disabled={disabled || loading}
        aria-busy={loading || undefined}
        {...rest}
      >
        {loading && <Spinner size="inherit" boxSize="1em" />}
        {!loading && leftIcon}
        {loading ? (loadingText ?? children) : children}
        {!loading && rightIcon}
      </ChakraButton>
    )
  },
)
