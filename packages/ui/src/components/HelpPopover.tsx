import { useId } from 'react'
import type { ReactNode } from 'react'
import { Button } from './Button'
import { Popover } from './Popover'
import { Text } from './Text'
import { CircleHelp } from '../icons'

/**
 * A help affordance that explains a MECHANISM.
 *
 * The boundary, and the reason this is not called `InfoTip`: a **Tooltip names a
 * control** ("Move up"). A **HelpPopover explains a mechanism** ("the block fills
 * top-down and stops"). If the content is one noun phrase, it is a Tooltip. If it
 * needs more than one sentence, or contains a number the reader has to reason
 * about, it is a HelpPopover.
 *
 * RATION IT: at most one per screen region, and never next to a self-evident
 * label. The failure mode this component invites is a blue "?" bolted beside every
 * label until the screen reads like a form with footnotes — which is exactly how a
 * designed screen turns generic. If the number's meaning can be derived from the
 * number, there is nothing to explain.
 *
 * Composes the existing `Popover` (no second mechanism, and it inherits the
 * in-modal `strategy: 'fixed'` fix for free) and consumes the `uiPopover` recipe,
 * overriding only `p` and `maxW`. There is deliberately no `helpPopover` recipe.
 */
export interface HelpPopoverProps {
  /** Names the SUBJECT, not the widget: "Injection budget". Becomes the content
   *  heading and, as `About the ${label}`, the trigger's accessible name. */
  label: string
  /** Body. @varic/ui primitives only — text and links. No form controls. */
  children: ReactNode
  /** Glyph px. 14 (default) aligns with textStyle="label"; 16 with body. */
  size?: 14 | 16
  /** Default 'bottom-start' — matches ModelPicker's positioning convention. */
  placement?: 'bottom-start' | 'bottom-end' | 'top-start' | 'top-end'
  /** Default '320px'. */
  maxW?: string
}

export function HelpPopover({
  label,
  children,
  size = 14,
  placement = 'bottom-start',
  maxW = '320px',
}: HelpPopoverProps) {
  const headingId = useId()
  return (
    <Popover positioning={{ placement, flip: true, gutter: 6 }}>
      <Popover.Trigger asChild>
        {/* `plain` is the repo's icon-only precedent and carries the recipe's
            _focusVisible ring. The 14px glyph is under a comfortable target, so
            5px of padding makes it 24x24 and -5px of margin keeps the adjacent
            label on its baseline. Popover.Trigger supplies aria-expanded /
            aria-controls / aria-haspopup — do not hand-roll them. */}
        <Button
          type="button"
          variant="plain"
          aria-label={`About ${label}`}
          color="fg.subtle"
          bg="transparent"
          p="5px"
          m="-5px"
          borderRadius="full"
          lineHeight="0"
          display="inline-flex"
          cursor="pointer"
          _hover={{ color: 'fg.default', bg: 'bg.hover' }}
          _open={{ color: 'accent.solid', bg: 'accent.subtle' }}
        >
          <CircleHelp size={size} strokeWidth={1.75} />
        </Button>
      </Popover.Trigger>

      {/* No close button: Escape, outside-click and re-clicking the trigger all
          close it, and Ark returns focus to the trigger. An "x" is chrome plus a
          focus stop. Focus DOES move into the content on open — the content is
          portalled to document.body, so a screen-reader user who never receives
          focus there would never hear it. Do not "fix" that. */}
      <Popover.Content p="14px 16px" maxW={maxW} aria-labelledby={headingId}>
        <Text textStyle="label" color="fg.muted" mb="8px" id={headingId}>{label}</Text>
        {children}
      </Popover.Content>
    </Popover>
  )
}
