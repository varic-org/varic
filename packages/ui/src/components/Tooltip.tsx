import { forwardRef } from 'react'
import type { ReactNode } from 'react'
import { Tooltip as ChakraTooltip, Portal } from '@chakra-ui/react'

/**
 * Tooltip — the label for a control that has no visible one.
 *
 * The header is icons now, so its tooltips are not decoration: they are the only
 * place the button's name exists. `title` technically provides that, but it waits
 * a second or two, renders in the OS's own style, and is invisible to a keyboard
 * user who tabs to the button. None of that is acceptable for the sole label.
 *
 * Portalled so it escapes any `overflow: hidden` ancestor — a tooltip clipped by
 * its own toolbar is the classic version of this bug.
 */
export interface TooltipProps {
  /** The label. Rendering nothing when it is empty keeps callers from having to guard. */
  label?: ReactNode
  children: ReactNode
  /** Where it sits relative to the trigger. Header controls want 'bottom'. */
  placement?: 'top' | 'bottom' | 'left' | 'right'
  /** ms before it opens. Short, because these are the only labels on screen. */
  openDelay?: number
  closeDelay?: number
  disabled?: boolean
}

export const Tooltip = forwardRef<HTMLDivElement, TooltipProps>(
  function Tooltip({ label, children, placement = 'bottom', openDelay = 250, closeDelay = 80, disabled }, ref) {
    if (!label || disabled) return <>{children}</>
    return (
      <ChakraTooltip.Root
        openDelay={openDelay}
        closeDelay={closeDelay}
        positioning={{ placement }}
      >
        <ChakraTooltip.Trigger asChild>{children}</ChakraTooltip.Trigger>
        <Portal>
          <ChakraTooltip.Positioner>
            <ChakraTooltip.Content
              ref={ref}
              // Inverted against the page, the way a tooltip has always read:
              // fg.default as the ground and bg.canvas as the text, so it flips
              // correctly in dark mode without a second set of tokens.
              bg="fg.default"
              color="bg.canvas"
              px="8px"
              py="5px"
              borderRadius="md"
              fontSize="12px"
              fontWeight={500}
              lineHeight="1.4"
              maxW="260px"
              boxShadow="sm"
              zIndex="tooltip"
            >
              {label}
            </ChakraTooltip.Content>
          </ChakraTooltip.Positioner>
        </Portal>
      </ChakraTooltip.Root>
    )
  },
)
