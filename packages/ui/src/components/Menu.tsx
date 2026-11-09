import type { ComponentProps } from 'react'
import { createContext, useContext, useId } from 'react'
import { Menu as ChakraMenu, Portal, chakra, useSlotRecipe } from '@chakra-ui/react'
import type { SystemStyleObject } from '@chakra-ui/react'
import { useModalPortalContainer } from './Modal'

interface Slots {
  content: SystemStyleObject
  item: SystemStyleObject
  label: SystemStyleObject
  separator: SystemStyleObject
  itemIndicator: SystemStyleObject
}

// Style ctx so sub-parts pick up recipe styles without re-deriving (mirrors Modal).
const MenuStyleCtx = createContext<Slots | null>(null)
const useSlots = () => useContext(MenuStyleCtx)!

export type MenuProps = ComponentProps<typeof ChakraMenu.Root>

export function Menu({ children, positioning, ...rest }: MenuProps) {
  const recipe = useSlotRecipe({ key: 'uiMenu' })
  const styles = recipe({}) as unknown as Slots
  // Inside a modal the content portals into Dialog.Content, which is overflow:hidden
  // — so position absolutely and it gets clipped. Fixed escapes that (the content
  // sets no transform, so it is not a containing block). Caller can still override.
  const inModal = !!useModalPortalContainer()
  const pos = inModal ? { strategy: 'fixed' as const, ...positioning } : positioning
  return (
    <ChakraMenu.Root positioning={pos} {...rest}>
      <MenuStyleCtx.Provider value={styles}>{children}</MenuStyleCtx.Provider>
    </ChakraMenu.Root>
  )
}

export type MenuTriggerProps = ComponentProps<typeof ChakraMenu.Trigger>
export function MenuTrigger(props: MenuTriggerProps) {
  return <ChakraMenu.Trigger {...props} />
}

export type MenuContentProps = ComponentProps<typeof ChakraMenu.Content>
export function MenuContent({ children, ...rest }: MenuContentProps) {
  // null outside a modal → Portal falls back to document.body, unchanged.
  const container = useModalPortalContainer()
  return (
    <Portal container={container ?? undefined}>
      <ChakraMenu.Positioner>
        <ChakraMenu.Content css={useSlots().content} {...rest}>
          {children}
        </ChakraMenu.Content>
      </ChakraMenu.Positioner>
    </Portal>
  )
}

export interface MenuItemProps extends Omit<ComponentProps<typeof ChakraMenu.Item>, 'value'> {
  value?: string
  tone?: 'default' | 'danger'
}
export function MenuItem({ value, tone = 'default', ...rest }: MenuItemProps) {
  const autoValue = useId()
  return (
    <ChakraMenu.Item
      value={value ?? autoValue}
      data-tone={tone === 'danger' ? 'danger' : undefined}
      css={useSlots().item}
      {...rest}
    />
  )
}

export interface MenuCheckboxItemProps
  extends Omit<ComponentProps<typeof ChakraMenu.CheckboxItem>, 'value'> {
  value?: string
}
export function MenuCheckboxItem({ value, children, ...rest }: MenuCheckboxItemProps) {
  const styles = useSlots()
  const autoValue = useId()
  return (
    <ChakraMenu.CheckboxItem value={value ?? autoValue} css={styles.item} {...rest}>
      <ChakraMenu.ItemIndicator css={styles.itemIndicator}>✓</ChakraMenu.ItemIndicator>
      {children}
    </ChakraMenu.CheckboxItem>
  )
}

export type MenuLabelProps = ComponentProps<typeof chakra.div>
export function MenuLabel(props: MenuLabelProps) {
  return <chakra.div css={useSlots().label} {...props} />
}

export type MenuSeparatorProps = ComponentProps<typeof ChakraMenu.Separator>
export function MenuSeparator(props: MenuSeparatorProps) {
  return <ChakraMenu.Separator css={useSlots().separator} {...props} />
}

Menu.Trigger = MenuTrigger
Menu.Content = MenuContent
Menu.Item = MenuItem
Menu.CheckboxItem = MenuCheckboxItem
Menu.Label = MenuLabel
Menu.Separator = MenuSeparator
