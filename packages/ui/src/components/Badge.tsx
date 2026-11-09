import { forwardRef } from 'react'
import { chakra } from '@chakra-ui/react'
import type { RecipeVariantProps, HTMLChakraProps } from '@chakra-ui/react'
import { badgeRecipe } from '../theme/recipes/badge.recipe'

const ChakraBadge = chakra('span', badgeRecipe)

type BadgeVariants = RecipeVariantProps<typeof badgeRecipe>

export type BadgeTone =
  | 'neutral'
  | 'accent'
  | 'success'
  | 'danger'
  | 'warning'
  | 'info'
  | 'backend'
  | 'frontend'
  | 'fullstack'
  | 'inProgress'

// tone -> { solid (text/border), subtle (bg) } token pair
const TONE: Record<BadgeTone, { solid: string; subtle: string }> = {
  neutral: { solid: 'fg.muted', subtle: 'bg.hover' },
  // Every other tone fills with its OWN subtle; accent filled with a neutral hover
  // grey, which read as accent-coloured only because the border and text carried it.
  // Move the accent off green and an "accent" badge is a grey pill with a coloured
  // outline — the odd one out. accent.subtle makes it match the family.
  accent: { solid: 'accent.solid', subtle: 'accent.subtle' },
  success: { solid: 'success.solid', subtle: 'success.subtle' },
  danger: { solid: 'danger.solid', subtle: 'danger.subtle' },
  warning: { solid: 'warning.solid', subtle: 'warning.subtle' },
  info: { solid: 'info.solid', subtle: 'info.subtle' },
  backend: { solid: 'type.backend.solid', subtle: 'type.backend.subtle' },
  frontend: { solid: 'type.frontend.solid', subtle: 'type.frontend.subtle' },
  fullstack: { solid: 'type.fullstack.solid', subtle: 'type.fullstack.subtle' },
  inProgress: { solid: 'status.inProgress.solid', subtle: 'status.inProgress.subtle' },
}

export interface BadgeProps
  extends Omit<HTMLChakraProps<'span'>, 'color'>,
    BadgeVariants {
  tone?: BadgeTone
}

export const Badge = forwardRef<HTMLSpanElement, BadgeProps>(
  function Badge({ tone = 'neutral', variant = 'subtle', ...rest }, ref) {
    const t = TONE[tone]
    // Reproduce today's look: subtle bg, 1px border at tone color, tone-colored text.
    const palette =
      variant === 'solid'
        ? { bg: t.solid, color: 'fg.onAccent', border: '1px solid transparent' }
        : variant === 'outline'
          ? { bg: 'transparent', color: t.solid, border: '1px solid', borderColor: t.solid }
          : { bg: t.subtle, color: t.solid, border: '1px solid', borderColor: t.solid }
    return <ChakraBadge ref={ref} variant={variant} {...palette} {...rest} />
  },
)
