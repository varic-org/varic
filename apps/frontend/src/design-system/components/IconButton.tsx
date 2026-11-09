import type { ReactNode } from 'react'
import { Button } from '@varic/ui'

interface IconButtonProps {
  /** Required — there's no text label, so assistive tech needs this. */
  'aria-label': string
  /** The icon (e.g. a lucide <X />). */
  children: ReactNode
  onClick?: () => void
  title?: string
  /** Semantic token, forwarded to Button. */
  color?: string
  disabled?: boolean
}

/**
 * Shared icon-only button. Wraps @varic/ui <Button variant="plain"> so it
 * inherits the recipe's _focusVisible ring — replacing the raw
 * `<Box as="span" onClick>✕</Box>` affordances that had no button semantics
 * and no focus ring.
 */
export function IconButton({ 'aria-label': ariaLabel, children, onClick, title, color, disabled }: IconButtonProps) {
  return (
    <Button
      variant="plain"
      aria-label={ariaLabel}
      onClick={onClick}
      title={title}
      // Default to a REAL token, never the recipe's `color: inherit`. An icon-only
      // control that inherits takes whatever colour its mount point happens to carry,
      // so the same button is readable in one panel and nearly invisible in another —
      // which is how the Changes header's maximise/close ended up washed out in light
      // mode. fg.muted is the secondary-chrome colour in both themes; hover goes to
      // fg.default so the affordance strengthens rather than just fading.
      color={color ?? 'fg.muted'}
      disabled={disabled}
      p="4px"
      display="inline-flex"
      alignItems="center"
      justifyContent="center"
      lineHeight="0"
      borderRadius="6px"
      _hover={color ? { opacity: 0.7 } : { color: 'fg.default', bg: 'bg.hover' }}
    >
      {children}
    </Button>
  )
}
