import { defineRecipe } from '@chakra-ui/react'

// Heights calibrated to TODAY: md ~32px (7px pad + 14px text), NOT 36px.
export const buttonRecipe = defineRecipe({
  className: 'ui-button',
  base: {
    display: 'inline-flex',
    alignItems: 'center',
    justifyContent: 'center',
    gap: '2',
    fontFamily: 'body',
    fontWeight: '600',
    borderRadius: 'md',
    cursor: 'pointer',
    userSelect: 'none',
    transition: 'background 0.12s, opacity 0.12s, border-color 0.12s',
    whiteSpace: 'nowrap',
    // Default (md) sizing anchored in base so it always applies; size variants
    // below refine sm/lg. plain/link override these back to auto/0.
    height: '32px',
    minH: '32px',
    px: '4',
    fontSize: '14px',
    _disabled: { opacity: 0.5, cursor: 'not-allowed' },
    _focusVisible: {
      outline: '2px solid',
      outlineColor: 'focusRing',
      outlineOffset: '2px',
    },
  },
  variants: {
    variant: {
      solid: {
        bg: 'accent.solid',
        color: 'fg.onAccent',
        border: '1px solid transparent',
        _hover: { opacity: 0.9 },
      },
      outline: {
        bg: 'transparent',
        color: 'fg.default',
        border: '1px solid',
        borderColor: 'border.default',
        _hover: { bg: 'bg.hover' },
      },
      ghost: {
        bg: 'transparent',
        color: 'fg.default',
        border: '1px solid transparent',
        _hover: { bg: 'bg.hover' },
      },
      danger: {
        bg: 'danger.solid',
        color: 'fg.onAccent',
        border: '1px solid transparent',
        _hover: { opacity: 0.9 },
      },
      link: {
        bg: 'transparent',
        color: 'fg.muted',
        border: 'none',
        padding: '0',
        height: 'auto',
        fontWeight: '400',
        _hover: { color: 'fg.default', textDecoration: 'underline' },
      },
      // Unstyled text/nav button: no bg, no hover-bg, no forced control height,
      // inherits font. For nav/text affordances that must not get ghost's hover-bg.
      plain: {
        bg: 'transparent',
        color: 'inherit',
        border: 'none',
        padding: '0',
        height: 'auto',
        minH: 'auto',
        fontSize: 'inherit',
        fontWeight: 'inherit',
        _hover: {},
      },
    },
    size: {
      sm: { height: '26px', minH: '26px', px: '3', fontSize: '13px' },
      md: { height: '32px', minH: '32px', px: '4', fontSize: '14px' },
      lg: { height: '38px', minH: '38px', px: '5', fontSize: '15px' },
    },
    fullWidth: {
      true: { width: '100%' },
    },
  },
  // size is defined after variant, so its height/px would otherwise win for the
  // heightless variants. Force auto control sizing for link/plain across every size.
  compoundVariants: [
    {
      variant: 'plain',
      css: { height: 'auto', minH: 'auto', px: '0', fontSize: 'inherit' },
    },
    {
      variant: 'link',
      css: { height: 'auto', minH: 'auto', px: '0' },
    },
  ],
  defaultVariants: {
    variant: 'solid',
    size: 'md',
  },
})
