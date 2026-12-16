import type { ComponentProps } from 'react'
import { createContext, useContext } from 'react'
import { Popover as ChakraPopover, Portal, useSlotRecipe } from '@chakra-ui/react'
import type { SystemStyleObject } from '@chakra-ui/react'
import { useModalPortalContainer } from './Modal'

interface Slots {
  content: SystemStyleObject
}

// Style ctx so sub-parts pick up recipe styles without re-deriving (mirrors Menu).
const PopoverStyleCtx = createContext<Slots | null>(null)
const useSlots = () => useContext(PopoverStyleCtx)!

export type PopoverProps = ComponentProps<typeof ChakraPopover.Root>

// A generic surface, unlike Menu: no role="menu" keyboard machine, so it can
// host an input (the model picker's search — Menu.tsx's own comments document
// why a credential/search field inside role="menu" is unreachable).
export function Popover({ children, positioning, ...rest }: PopoverProps) {
  const recipe = useSlotRecipe({ key: 'uiPopover' })
  const styles = recipe({}) as unknown as Slots
  // Inside a modal the content portals into Dialog.Content, which is overflow:hidden
  // — so position absolutely and it gets clipped. Fixed escapes that (the content
  // sets no transform, so it is not a containing block). Caller can still override.
  const inModal = !!useModalPortalContainer()
  const pos = inModal ? { strategy: 'fixed' as const, ...positioning } : positioning
  return (
    <ChakraPopover.Root positioning={pos} {...rest}>
      <PopoverStyleCtx.Provider value={styles}>{children}</PopoverStyleCtx.Provider>
    </ChakraPopover.Root>
  )
}

export type PopoverTriggerProps = ComponentProps<typeof ChakraPopover.Trigger>
export function PopoverTrigger(props: PopoverTriggerProps) {
  return <ChakraPopover.Trigger {...props} />
}

// Positions the content against an element that is not the trigger — a coach mark on a
// control whose own click must do its own job, not toggle the popover.
export type PopoverAnchorProps = ComponentProps<typeof ChakraPopover.Anchor>
export function PopoverAnchor(props: PopoverAnchorProps) {
  return <ChakraPopover.Anchor {...props} />
}

export type PopoverContentProps = ComponentProps<typeof ChakraPopover.Content>
export function PopoverContent({ children, ...rest }: PopoverContentProps) {
  // null outside a modal → Portal falls back to document.body, unchanged.
  const container = useModalPortalContainer()
  return (
    <Portal container={container ?? undefined}>
      <ChakraPopover.Positioner>
        <ChakraPopover.Content css={useSlots().content} {...rest}>
          {children}
        </ChakraPopover.Content>
      </ChakraPopover.Positioner>
    </Portal>
  )
}

Popover.Trigger = PopoverTrigger
Popover.Anchor = PopoverAnchor
Popover.Content = PopoverContent
