// TOASTS — one sentence about something that JUST HAPPENED: a save, a removal, a switch
// flipped. It appears in the bottom-right corner and takes itself away.
//
// TWO PIECES, AND ONLY ONE OF THEM IS MOUNTED. `toaster` is a module-level singleton any
// screen can call from a handler; `<Toaster />` is the renderer, mounted ONCE by
// `UIProvider`, so no screen has to remember to place it. That is the whole point of moving
// this into the design system: the app carried four hand-rolled versions in different
// corners with different lifetimes, and one of them painted itself with colour literals
// instead of tokens.
//
// WHY CHAKRA'S TOASTER AND NOT A FIXED BOX. The first version here was a positioned Box
// with its own live region, which is what the screens already did by hand. It shows exactly
// one message: a second one replaces the first, so a ship notice from the shell and a queue
// notice from a tab would fight over the slot. The machine underneath handles what a
// hand-rolled box does not: a queue, placement, pause-on-hover, an exit animation, a close
// control, and the live-region wiring — `role="status"` for an outcome and `role="alert"`
// for a failure, announced without the empty-region trick a static node needs.
//
// WHAT A TOAST IS NOT. It is gone in seconds and nothing here is clickable but the close
// control, so anything the reader must ACT on belongs where the action is — a field's
// error, a row's sentence, a dialog's line. Use this for outcomes that are already complete.
import { Portal, Toast as ChakraToast, Toaster as ChakraToaster, createToaster } from '@chakra-ui/react'

/**
 * Raise a toast from anywhere: `toaster.create({ description: 'Sentry saved.' })`.
 *
 * `type` decides the politeness the reader gets: the default reports something that worked
 * (`role="status"`), `'error'` interrupts (`role="alert"`). Five seconds is the default
 * life; pass `duration` for a longer one, and `Infinity` for a message that waits to be
 * dismissed — which should be rare, because a notice nobody can act on does not earn a
 * permanent corner.
 */
export const toaster = createToaster({
  placement: 'bottom-end',
  // A second toast stacks under the first rather than replacing it: two screens can report
  // at once (a stream shipping while a ticket queues) and neither loses its sentence.
  overlap: false,
  gap: 10,
  pauseOnPageIdle: true,
})

/**
 * The renderer. `UIProvider` mounts exactly one — screens call `toaster`, never this.
 */
export function Toaster() {
  return (
    <Portal>
      {/* `insetInline` on narrow screens so the card keeps the page's own side gutter. */}
      <ChakraToaster toaster={toaster} insetInline={{ mdDown: '16px' }}>
        {toast => (
          <ChakraToast.Root
            width={{ base: 'full', md: '360px' }}
            bg="bg.surface"
            color="fg.default"
            border="1px solid"
            borderColor={toast.type === 'error' ? 'danger.solid' : 'border.default'}
            borderRadius="8px"
            px="14px"
            py="10px"
            boxShadow="md"
          >
            {toast.title ? (
              <ChakraToast.Title textStyle="h4" color="fg.default">{toast.title}</ChakraToast.Title>
            ) : null}
            {toast.description ? (
              <ChakraToast.Description textStyle="bodySmall" color="fg.default" lineHeight="1.45">
                {toast.description}
              </ChakraToast.Description>
            ) : null}
            {/* Only where the message waits: a five-second notice with a close button asks
                the reader to decide about something that is already leaving. */}
            {toast.meta?.closable ? <ChakraToast.CloseTrigger /> : null}
          </ChakraToast.Root>
        )}
      </ChakraToaster>
    </Portal>
  )
}
