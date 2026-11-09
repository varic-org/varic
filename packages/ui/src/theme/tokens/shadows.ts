import { defineSemanticTokens } from '@chakra-ui/react'

// Crisp elevation (2026-08-11): definition comes from hairline borders, not from
// diffuse blur — a soft floaty shadow is what made the UI read "templated". xs/sm
// are near-flat contact shadows; md still lands on modals, where a real float is
// the point. focus is the a11y ring.
export const shadows = defineSemanticTokens.shadows({
  xs: { value: { _light: '0 1px 2px rgba(23,26,44,0.05)', _dark: '0 1px 2px rgba(0,0,0,0.35)' } },
  sm: { value: { _light: '0 1px 3px rgba(23,26,44,0.08)', _dark: '0 1px 3px rgba(0,0,0,0.45)' } },
  md: {
    value: {
      _light: '0 4px 14px rgba(23,26,44,0.12)',
      _dark: '0 4px 14px rgba(0,0,0,0.55)',
    },
  },
  // Palette-aware: the ring used to be a hard-coded green rgba, which would have
  // stayed green under iris. It now reads the palette's own focus-ring alpha.
  focus: {
    value: '0 0 0 3px {colors.focusRingAlpha}',
  },
})
