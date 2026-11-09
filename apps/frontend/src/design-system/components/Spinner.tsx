import { Box } from '@varic/ui'

interface SpinnerProps {
  /** Diameter in px. Defaults to 16. */
  size?: number
  'aria-label'?: string
}

/**
 * Shared loading spinner — one rotating ring, one animation. Replaces the
 * per-file hand-rolled spinners that each defined their own @keyframes. The
 * single `@keyframes ui-spin` lives in styles/globals.css; everything here is
 * semantic tokens so it flips in dark mode.
 */
export function Spinner({ size = 16, 'aria-label': ariaLabel = 'Loading' }: SpinnerProps) {
  return (
    <Box
      role="status"
      aria-label={ariaLabel}
      width={`${size}px`}
      height={`${size}px`}
      border="2px solid"
      borderColor="border.default"
      borderTopColor="accent.solid"
      borderRadius="full"
      animation="ui-spin 0.7s linear infinite"
      flexShrink={0}
    />
  )
}
