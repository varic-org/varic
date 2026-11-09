import { chakra } from '@chakra-ui/react'
import { Badge } from './Badge'
import type { BadgeTone } from './Badge'

export interface StatusBadgeProps {
  /** Rendered verbatim — the caller owns the wording. */
  label: string
  /** Token-driven palette. Ignored when `color` + `fill` are given. */
  tone?: BadgeTone
  /**
   * Explicit palette, for statuses whose colour comes from a runtime visual map
   * rather than a tone token (the control panel's runner + job state machines).
   * The border is drawn at `${color}44` — the pill those screens already had, which
   * the tone path cannot express — so both behaviours stay instead of one silently
   * repainting the other.
   */
  color?: string
  fill?: string
}

export function StatusBadge({ label, tone = 'neutral', color, fill }: StatusBadgeProps) {
  if (color && fill) {
    return (
      <chakra.span
        display="inline-block"
        textStyle="h2"
        fontSize="11px"
        fontWeight={600}
        px="8px"
        py="2px"
        borderRadius="20px"
        color={color}
        bg={fill}
        border="1px solid"
        borderColor={`${color}44`}
        whiteSpace="nowrap"
      >
        {label}
      </chakra.span>
    )
  }
  return (
    <Badge tone={tone} variant="subtle" size="sm" shape="pill">
      {label}
    </Badge>
  )
}
