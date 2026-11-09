import { defineSlotRecipe } from '@chakra-ui/react'

// Slot recipe layered onto Chakra Dialog. Reproduces hand-rolled modals:
// overlay rgba(0,0,0,0.6), card bg + 1px border, radius lg, subtle md shadow, maxH 90vh scroll body.
//
// STACKING: a dialog opened from a dialog sits above it, backdrop included. Zag numbers each open
// layer (`--layer-index`, 0 for the first) on its backdrop and positioner; every layer takes two
// steps above the one beneath, its backdrop one below its own positioner, so the backdrop of a
// nested dialog dims the dialog it was opened from. A fixed z-index put the second backdrop
// under the first dialog: the parent stayed bright.
export const MODAL_Z = {
  backdrop: 'calc(var(--modal-z) + 2 * var(--layer-index, 0) - 1)',
  positioner: 'calc(var(--modal-z) + 2 * var(--layer-index, 0))',
}
export const modalSlotRecipe = defineSlotRecipe({
  className: 'ui-modal',
  slots: ['backdrop', 'positioner', 'content', 'header', 'title', 'body', 'footer', 'closeTrigger'],
  base: {
    backdrop: {
      bg: 'overlay',
      '--modal-z': 'zIndex.modal',
      zIndex: MODAL_Z.backdrop,
    },
    positioner: {
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      position: 'fixed',
      inset: '0',
      '--modal-z': 'zIndex.modal',
      zIndex: MODAL_Z.positioner,
      p: '4',
    },
    content: {
      bg: 'bg.surface',
      color: 'fg.default',
      border: '1px solid',
      borderColor: 'border.default',
      borderRadius: 'lg',
      boxShadow: 'md',
      width: '100%',
      maxH: '90vh',
      display: 'flex',
      flexDirection: 'column',
      overflow: 'hidden',
    },
    header: {
      borderBottom: '1px solid',
      borderColor: 'border.default',
      flexShrink: 0,
      // Default (md) padding anchored in base so it always applies; size variants refine.
      px: '28px',
      py: '18px',
    },
    title: {
      fontFamily: 'heading',
      fontSize: '18px',
      color: 'fg.default',
    },
    body: {
      overflowY: 'auto',
      flex: '1',
      px: '28px',
      py: '22px',
    },
    footer: {
      borderTop: '1px solid',
      borderColor: 'border.default',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'flex-end',
      gap: '2.5',
      flexShrink: 0,
      px: '28px',
      py: '18px',
    },
    closeTrigger: {
      color: 'fg.muted',
      cursor: 'pointer',
      _hover: { color: 'fg.default' },
    },
  },
  variants: {
    // Padding calibrated to the original hand-rolled modals (~24–28px). The single-pad
    // 28px family (EditTicket/NewTicket/delete-confirm) is the parity target; header/footer
    // run a touch tighter than the body to preserve the divider rhythm.
    size: {
      sm: {
        content: { maxW: '440px' },
        header: { px: '24px', py: '16px' },
        body: { px: '24px', py: '18px' },
        footer: { px: '24px', py: '16px' },
      },
      md: {
        content: { maxW: '560px' },
        header: { px: '28px', py: '18px' },
        body: { px: '28px', py: '22px' },
        footer: { px: '28px', py: '18px' },
      },
      lg: {
        content: { maxW: '640px' },
        header: { px: '28px', py: '18px' },
        body: { px: '28px', py: '24px' },
        footer: { px: '28px', py: '18px' },
      },
      xl: {
        content: { maxW: '800px' },
        header: { px: '28px', py: '18px' },
        body: { px: '28px', py: '24px' },
        footer: { px: '28px', py: '18px' },
      },
      // The widest fixed size, added for the Integrations browse dialog: a responsive
      // `minmax(238px, 1fr)` catalog grid holds three columns without truncating a blurb
      // at 860 and truncates one at 800. Nothing else in the product needs it yet.
      '2xl': {
        content: { maxW: '860px' },
        header: { px: '28px', py: '18px' },
        body: { px: '28px', py: '24px' },
        footer: { px: '28px', py: '18px' },
      },
      // For the create-project wizard: its fields sit in a column beside a 186px label column,
      // so the dialog has to be this wide for an `owner/repository` picker to show a long
      // name whole (about 670px of field at 960, against 513 at 800).
      '3xl': {
        content: { maxW: '960px' },
        header: { px: '28px', py: '18px' },
        body: { px: '28px', py: '24px' },
        footer: { px: '28px', py: '18px' },
      },
      // For "Connect an AI provider": every provider card with its key, sign-in or server
      // form open side by side reads best wider than the wizard.
      '4xl': {
        content: { maxW: '1120px' },
        header: { px: '32px', py: '20px' },
        body: { px: '32px', py: '28px' },
        footer: { px: '32px', py: '20px' },
      },
      full: {
        content: { maxW: '100vw', maxH: '100vh', height: '100vh', borderRadius: 'none' },
        header: { px: '28px', py: '18px' },
        body: { px: '28px', py: '24px' },
        footer: { px: '28px', py: '18px' },
      },
    },
    /**
     * HEIGHT THAT DOES NOT DEPEND ON CONTENT.
     *
     * A dialog whose body filters in place — a searchable catalog, a picker — resizes and
     * re-centres on every keystroke if its height is content-derived. Measured on the
     * Integrations browse dialog before this existed: 900px unfiltered, 335 on "warehouse", 318
     * on a miss, 440 on "post", with the top edge walking 50 → 341 → 280. The dialog never
     * remounted and never lost focus; it just flickered, which was enough.
     *
     * With this on, the content is a fixed-height flex column: header and footer are
     * `flex: 0 0 auto`, and the ONE scrolling child must carry `flex="1" minH="0"` —
     * without `minH: 0` a flex child refuses to shrink below its content and the overflow
     * escapes upward as height again.
     */
    fixedHeight: {
      true: { content: { height: 'min(640px, 88vh)' } },
    },
  },
  defaultVariants: {
    size: 'md',
  },
})
