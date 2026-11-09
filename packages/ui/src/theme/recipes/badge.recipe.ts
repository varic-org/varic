import { defineRecipe } from '@chakra-ui/react'

// Today's badge = subtle / sm / pill: 11px/600, px 8 py 2, radius 20px, bg + 1px border @ tone color.
export const badgeRecipe = defineRecipe({
  className: 'ui-badge',
  base: {
    display: 'inline-flex',
    alignItems: 'center',
    fontFamily: 'body',
    fontWeight: '600',
    whiteSpace: 'nowrap',
    lineHeight: '1.4',
    // Default (sm) sizing anchored in base so it always applies; size variant refines md.
    fontSize: '11px',
    px: '2',
    py: '0.5',
  },
  variants: {
    size: {
      sm: { fontSize: '11px', px: '2', py: '0.5' },
      md: { fontSize: '12px', px: '2.5', py: '1' },
    },
    shape: {
      pill: { borderRadius: 'full' },
      square: { borderRadius: 'sm' },
    },
    // tone+variant interaction is resolved in the Badge component (token-driven colors),
    // because the subtle look mixes a solid border at alpha with a subtle bg.
    variant: {
      subtle: {},
      solid: {},
      outline: { bg: 'transparent' },
    },
  },
  defaultVariants: {
    size: 'sm',
    shape: 'pill',
    variant: 'subtle',
  },
})
