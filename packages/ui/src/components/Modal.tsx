import type { ComponentProps, ReactNode, RefObject } from 'react'
import { createContext, useContext, useRef } from 'react'
import { Dialog, Portal, useSlotRecipe } from '@chakra-ui/react'
import type { SystemStyleObject } from '@chakra-ui/react'

type ModalSize = 'sm' | 'md' | 'lg' | 'xl' | '2xl' | '3xl' | '4xl' | 'full'

export interface ModalProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  size?: ModalSize
  /** Pin the dialog's height so filtering its body cannot resize or re-centre it. The one
   *  scrolling child then owns the overflow and must carry `flex="1" minH="0"`. */
  fixedHeight?: boolean
  closeOnOverlayClick?: boolean
  closeOnEsc?: boolean
  initialFocusEl?: () => HTMLElement | null
  /** Where focus lands on close, when what opened the dialog is gone by then (a menu item). */
  finalFocusEl?: () => HTMLElement | null
  'aria-label'?: string
  children: ReactNode
}

interface Slots {
  backdrop: SystemStyleObject
  positioner: SystemStyleObject
  content: SystemStyleObject
  header: SystemStyleObject
  title: SystemStyleObject
  body: SystemStyleObject
  footer: SystemStyleObject
  closeTrigger: SystemStyleObject
}

function useModalStyles(size: ModalSize, fixedHeight: boolean): Slots {
  const recipe = useSlotRecipe({ key: 'modal' })
  return recipe({ size, fixedHeight }) as unknown as Slots
}

// A modal dialog sets pointer-events:none on the whole document and aria-hides
// everything except Dialog.Content (see @zag-js/dialog: modal → pointerBlocking +
// ariaHidden + trapFocus). So a menu/popover that portals to document.body while a
// modal is open lands in that dead zone: it mounts, but it is unclickable and
// invisible to screen readers. Descendants read this ref and portal INTO the
// content instead. Null when not inside a modal.
const ModalPortalCtx = createContext<RefObject<HTMLDivElement | null> | null>(null)

/** The element in-modal overlays must portal into, or null outside a modal. */
export const useModalPortalContainer = () => useContext(ModalPortalCtx)

export function Modal({
  open,
  onOpenChange,
  size = 'md',
  fixedHeight = false,
  closeOnOverlayClick = true,
  closeOnEsc = true,
  initialFocusEl,
  finalFocusEl,
  children,
  ...rest
}: ModalProps) {
  const styles = useModalStyles(size, fixedHeight)
  const contentRef = useRef<HTMLDivElement>(null)
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(e) => onOpenChange(e.open)}
      closeOnInteractOutside={closeOnOverlayClick}
      closeOnEscape={closeOnEsc}
      initialFocusEl={initialFocusEl}
      finalFocusEl={finalFocusEl}
      aria-label={rest['aria-label']}
    >
      <Portal>
        <Dialog.Backdrop css={styles.backdrop} />
        <Dialog.Positioner css={styles.positioner}>
          <Dialog.Content ref={contentRef} css={styles.content}>
            <ModalPortalCtx.Provider value={contentRef}>
              <ModalStyleCtx.Provider value={styles}>{children}</ModalStyleCtx.Provider>
            </ModalPortalCtx.Provider>
          </Dialog.Content>
        </Dialog.Positioner>
      </Portal>
    </Dialog.Root>
  )
}

// Style ctx so sub-slots pick up calibrated recipe styles without re-deriving size.
const ModalStyleCtx = createContext<Slots | null>(null)
const useSlots = () => useContext(ModalStyleCtx)!

export function ModalHeader({ children, ...rest }: ComponentProps<typeof Dialog.Header>) {
  return <Dialog.Header css={useSlots().header} {...rest}>{children}</Dialog.Header>
}
export function ModalTitle({ children, ...rest }: ComponentProps<typeof Dialog.Title>) {
  return <Dialog.Title css={useSlots().title} {...rest}>{children}</Dialog.Title>
}
export function ModalBody({ children, ...rest }: ComponentProps<typeof Dialog.Body>) {
  return <Dialog.Body css={useSlots().body} {...rest}>{children}</Dialog.Body>
}
export function ModalFooter({ children, ...rest }: ComponentProps<typeof Dialog.Footer>) {
  return <Dialog.Footer css={useSlots().footer} {...rest}>{children}</Dialog.Footer>
}
export function ModalCloseButton({ 'aria-label': ariaLabel = 'Close' }: { 'aria-label'?: string }) {
  return (
    <Dialog.CloseTrigger css={useSlots().closeTrigger} aria-label={ariaLabel}>
      ✕
    </Dialog.CloseTrigger>
  )
}

Modal.Header = ModalHeader
Modal.Title = ModalTitle
Modal.Body = ModalBody
Modal.Footer = ModalFooter
Modal.CloseButton = ModalCloseButton
